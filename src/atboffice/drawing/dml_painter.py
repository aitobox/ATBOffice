# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Shared Qt DrawingML fill, line, compound stroke, arrowhead and effect painter."""

from __future__ import annotations

import logging
import math
from collections.abc import Iterator
from functools import lru_cache
from typing import Any

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPainterPathStroker,
    QPen,
    QPixmap,
    QRadialGradient,
)

from atboffice.vfs.metafile import is_emf, is_wmf, render_metafile_to_image

logger = logging.getLogger(__name__)

DASH_PATTERNS: dict[str, list[float] | None] = {
    "solid": None,
    "dot": [1.0, 2.0],
    "dash": [4.0, 3.0],
    "lgDash": [8.0, 3.0],
    "dashDot": [4.0, 3.0, 1.0, 3.0],
    "lgDashDot": [8.0, 3.0, 1.0, 3.0],
    "lgDashDotDot": [8.0, 3.0, 1.0, 3.0, 1.0, 3.0],
    "sysDash": [3.0, 1.0],
    "sysDot": [1.0, 1.0],
    "sysDashDot": [3.0, 1.0, 1.0, 1.0],
    "sysDashDotDot": [3.0, 1.0, 1.0, 1.0, 1.0, 1.0],
}

CAP_STYLES: dict[str, Qt.PenCapStyle] = {
    "flat": Qt.PenCapStyle.FlatCap,
    "rnd": Qt.PenCapStyle.RoundCap,
    "sq": Qt.PenCapStyle.SquareCap,
}

JOIN_STYLES: dict[str, Qt.PenJoinStyle] = {
    "miter": Qt.PenJoinStyle.MiterJoin,
    "round": Qt.PenJoinStyle.RoundJoin,
    "bevel": Qt.PenJoinStyle.BevelJoin,
}


def dml_color(hex_color: str | None, alpha: float = 1.0) -> QColor:
    """Resolve a hex/named color string + alpha into a ``QColor``."""
    col = QColor(hex_color or "#000000")
    if not col.isValid():
        col = QColor("#000000")
    col.setAlphaF(max(0.0, min(1.0, float(alpha))))
    return col


def build_gradient_brush(
    stops: list[tuple[float, str, float]],
    rect: QRectF,
    angle: float = 90.0,
    grad_type: str = "lin",
    fill_to_rect: tuple[float, float, float, float] | None = None,
) -> QBrush:
    """Build a DrawingML linear, radial (``circle``), ``rect``, or ``shape`` gradient brush."""
    if not stops or rect.width() <= 0 or rect.height() <= 0:
        return QBrush(Qt.BrushStyle.NoBrush)

    if grad_type in ("circle", "rect", "shape"):
        if fill_to_rect is not None:
            left, top, right, bottom = fill_to_rect
            fx = (left + (1.0 - right)) * 0.5
            fy = (top + (1.0 - bottom)) * 0.5
        else:
            fx, fy = (0.5, 0.5) if grad_type in ("circle", "shape") else (0.0, 0.0)
        cx = rect.left() + rect.width() * fx
        cy = rect.top() + rect.height() * fy
        center = QPointF(cx, cy)
        corners = (
            rect.topLeft(),
            rect.topRight(),
            rect.bottomLeft(),
            rect.bottomRight(),
        )
        radius = max(math.hypot(pt.x() - cx, pt.y() - cy) for pt in corners)
        grad: QLinearGradient | QRadialGradient = QRadialGradient(center, max(1.0, radius))
    else:
        rad = math.radians(float(angle))
        dx, dy = math.cos(rad), math.sin(rad)
        half = (abs(rect.width() * dx) + abs(rect.height() * dy)) / 2.0
        c = rect.center()
        grad = QLinearGradient(
            QPointF(c.x() - dx * half, c.y() - dy * half),
            QPointF(c.x() + dx * half, c.y() + dy * half),
        )

    for pos, col, alpha in sorted(stops, key=lambda s: s[0]):
        grad.setColorAt(max(0.0, min(1.0, float(pos))), dml_color(col, alpha))
    return QBrush(grad)


def _colored_mask(raw: bytes, fill: Any) -> QImage:
    """The black and white picture ``raw`` in the two colours of ``fill`` (#1295).

    Word paints its black in ``color2`` of the VML fill and its white in ``color`` (#1320).
    """
    picture = QImage.fromData(raw)
    if picture.isNull():
        return picture
    paper = QImage(picture.size(), QImage.Format.Format_RGB32)
    paper.fill(Qt.GlobalColor.white)  # what is see-through is like white
    canvas = QPainter(paper)
    canvas.drawImage(0, 0, picture)
    canvas.end()
    mask = paper.convertToFormat(QImage.Format.Format_Grayscale8)
    black = dml_color(fill.bg_color, fill.bg_alpha)
    white = dml_color(fill.color, fill.alpha)
    ends = list(zip(black.getRgbF(), white.getRgbF(), strict=True))
    table = [
        QColor.fromRgbF(*(a + (b - a) * level / 255.0 for a, b in ends)).rgba()
        for level in range(256)
    ]
    # Grey levels and palette indexes are the same bytes.
    bits = bytes(mask.constBits())
    size = (mask.width(), mask.height(), mask.bytesPerLine())
    colored = QImage(bits, *size, QImage.Format.Format_Indexed8)
    colored.setColorTable(table)
    return colored.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)


@lru_cache(maxsize=16)
def _metafile_image(data: bytes) -> QImage | None:
    """The picture of a WMF or EMF, which Qt cannot read; None for other data (#1379)."""
    try:
        return render_metafile_to_image(data) if is_wmf(data) or is_emf(data) else None
    except Exception:
        logger.warning("Could not render the metafile of a fill", exc_info=True)
        return None


def paint_dml_fill(
    painter: QPainter,
    path: QPainterPath,
    rect: QRectF,
    fill: Any,
) -> None:
    """Paint any ``DmlFill`` (solid, gradient, pattern, blip) clipped/filled into ``path``."""
    kind = getattr(fill, "kind", "none") if fill is not None else "none"
    if kind == "none":
        return
    if kind == "gradient" and getattr(fill, "stops", None):
        brush = build_gradient_brush(
            fill.stops,
            rect,
            angle=getattr(fill, "angle", 90.0),
            grad_type=getattr(fill, "grad_type", "lin") or "lin",
            fill_to_rect=getattr(fill, "fill_to_rect", None),
        )
        if brush.style() != Qt.BrushStyle.NoBrush:
            painter.fillPath(path, brush)
        return
    if kind == "pattern":
        from atboffice.modules.common.pattern_defs import create_pattern_brush

        fg = dml_color(getattr(fill, "color", "#000000"), getattr(fill, "alpha", 1.0))
        bg = dml_color(getattr(fill, "bg_color", "#FFFFFF"), getattr(fill, "bg_alpha", 1.0))
        brush = create_pattern_brush(getattr(fill, "pattern", "pct50") or "pct50", fg, bg)
        painter.fillPath(path, brush)
        return
    if kind == "blip":
        raw = getattr(fill, "image_bytes", None)
        if not raw:
            return
        pix = QPixmap()
        if getattr(fill, "blip_mask", False):
            pix = QPixmap.fromImage(_colored_mask(raw, fill))
        elif not pix.loadFromData(raw):
            played = _metafile_image(raw)
            if played is None:
                return
            pix = QPixmap.fromImage(played)
        if pix.isNull():
            return
        src_rect = getattr(fill, "src_rect", None)
        if src_rect is not None:
            left, top, right, bottom = src_rect
            sx = round(left * pix.width())
            sy = round(top * pix.height())
            sw = max(1, round((1.0 - left - right) * pix.width()))
            sh = max(1, round((1.0 - top - bottom) * pix.height()))
            pix = pix.copy(sx, sy, sw, sh)
        fill_rect = getattr(fill, "fill_rect", None)
        if fill_rect is not None:
            left, top, right, bottom = fill_rect
            if left + right >= 1.0 or top + bottom >= 1.0:
                return  # nothing is left for the picture
            w, h = rect.width(), rect.height()
            rect = rect.adjusted(left * w, top * h, -right * w, -bottom * h)
        painter.save()
        painter.setClipPath(path)
        target = rect.toRect()
        if getattr(fill, "blip_tile", False):
            painter.drawTiledPixmap(target, pix)
        else:
            painter.drawPixmap(target, pix)
        painter.restore()
        return
    col = dml_color(getattr(fill, "color", "#000000"), getattr(fill, "alpha", 1.0))
    painter.fillPath(path, QBrush(col))


def build_dml_pen(
    color: QColor,
    width_px: float,
    *,
    dash: str = "solid",
    custom_dash: list[float] | None = None,
    cap: str = "flat",
    join: str = "miter",
    miter_limit: float | None = None,
) -> QPen:
    """Build a ``QPen`` honoring preset/custom dashes, cap, and join styles.

    ``miter_limit`` is that of DrawingML; without one Qt's own stays.
    """
    pen = QPen(color, max(0.5, float(width_px)), Qt.PenStyle.SolidLine)
    pen.setCapStyle(CAP_STYLES.get(cap or "flat", Qt.PenCapStyle.FlatCap))
    pen.setJoinStyle(JOIN_STYLES.get(join or "miter", Qt.PenJoinStyle.MiterJoin))
    if miter_limit is not None:
        # Qt measures a corner from the edge of the line, about half of its whole length.
        pen.setMiterLimit(miter_limit / 2.0)
    if custom_dash:
        pat = [
            float(x)
            for x in custom_dash
            if isinstance(x, (int, float)) and math.isfinite(x) and x > 0.0
        ]
        if pat:
            if len(pat) % 2 != 0:
                pat.append(pat[-1])
            pen.setDashPattern(pat)
            return pen
    if dash in DASH_PATTERNS:
        pat = DASH_PATTERNS[dash]
        if pat:
            pen.setDashPattern(pat)
    elif dash == "dash":
        pen.setStyle(Qt.PenStyle.DashLine)
    elif dash == "dot":
        pen.setStyle(Qt.PenStyle.DotLine)
    elif dash == "dashDot":
        pen.setStyle(Qt.PenStyle.DashDotLine)
    elif dash == "dashDotDot":
        pen.setStyle(Qt.PenStyle.DashDotDotLine)
    return pen


def stroke_dml_path(
    painter: QPainter,
    path: QPainterPath,
    pen: QPen,
    cmpd: str = "sng",
    *,
    dashed: bool = False,
) -> None:
    """Stroke ``path`` with ``pen`` and optional DrawingML compound style (``dbl``, ``tri`` ...).

    ``dashed`` interrupts compound lines as well.
    """
    if pen.style() == Qt.PenStyle.NoPen:
        return
    if not cmpd or cmpd == "sng":
        painter.strokePath(path, pen)
        return

    w = max(2.0, pen.widthF())

    def _stroked(stroke_w: float) -> QPainterPath:
        stroker = QPainterPathStroker()
        stroker.setWidth(stroke_w)
        stroker.setCapStyle(pen.capStyle())
        stroker.setJoinStyle(pen.joinStyle())
        stroker.setMiterLimit(pen.miterLimit())
        if dashed and pen.dashPattern():  # counted in widths of the line
            stroker.setDashPattern([length * w / stroke_w for length in pen.dashPattern()])
        return stroker.createStroke(path)

    if cmpd == "dbl":
        outline = _stroked(w).subtracted(_stroked(w * 0.34))
    elif cmpd == "thickThin":
        outer = _stroked(w)
        gap = _stroked(w * 0.62).subtracted(_stroked(w * 0.34))
        outline = outer.subtracted(gap)
    elif cmpd == "thinThick":
        outer = _stroked(w)
        gap = _stroked(w * 0.66).subtracted(_stroked(w * 0.38))
        outline = outer.subtracted(gap)
    elif cmpd == "tri":
        outer = _stroked(w).subtracted(_stroked(w * 0.62))
        inner = _stroked(w * 0.22)
        outline = outer.united(inner)
    else:
        painter.strokePath(path, pen)
        return

    painter.save()
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(pen.brush())
    painter.drawPath(outline)
    painter.restore()


def _arrow_markers(
    path: QPainterPath, width: float, head: dict[str, Any] | None, tail: dict[str, Any] | None
) -> Iterator[tuple[QPainterPath, bool]]:
    """The markers at the ends of ``path`` for a line of ``width``, and whether each is filled."""
    if path.isEmpty() or path.elementCount() < 2:
        return
    size_map = {"sm": 2.0, "med": 3.0, "lg": 5.0}
    for end, pct, toward in ((head, 0.0, 0.02), (tail, 1.0, 0.98)):
        if not isinstance(end, dict) or end.get("type") in (None, "none"):
            continue
        tip = path.pointAtPercent(pct)
        back = path.pointAtPercent(toward)
        dx, dy = tip.x() - back.x(), tip.y() - back.y()
        length = math.hypot(dx, dy)
        if length < 1e-6:
            continue
        ux, uy = dx / length, dy / length
        alen = width * size_map.get(str(end.get("len", "med")), 3.0) + 4.0
        awid = width * size_map.get(str(end.get("w", "med")), 3.0) / 2.0 + 2.5
        base = QPointF(tip.x() - ux * alen, tip.y() - uy * alen)
        left = QPointF(base.x() - uy * awid, base.y() + ux * awid)
        right = QPointF(base.x() + uy * awid, base.y() - ux * awid)
        kind = end.get("type")
        marker = QPainterPath()
        if kind == "oval":
            marker.addEllipse(tip, awid, awid)
        elif kind == "diamond":
            marker.moveTo(tip)
            marker.lineTo(left)
            marker.lineTo(QPointF(tip.x() - ux * alen * 2.0, tip.y() - uy * alen * 2.0))
            marker.lineTo(right)
            marker.closeSubpath()
        elif kind == "arrow":
            marker.moveTo(left)
            marker.lineTo(tip)
            marker.lineTo(right)
        else:  # triangle / stealth
            notch = QPointF(tip.x() - ux * alen * 0.6, tip.y() - uy * alen * 0.6)
            marker.moveTo(tip)
            marker.lineTo(left)
            if kind == "stealth":
                marker.lineTo(notch)
            marker.lineTo(right)
            marker.closeSubpath()
        yield marker, kind != "arrow"


def paint_dml_arrow_heads(
    painter: QPainter,
    path: QPainterPath,
    pen: QPen,
    head: dict[str, Any] | None,
    tail: dict[str, Any] | None,
) -> None:
    """Paint DrawingML ``headEnd`` and ``tailEnd`` markers along ``path``."""
    if pen.style() == Qt.PenStyle.NoPen:
        return
    lw = max(1.0, pen.widthF())
    painter.save()
    painter.setPen(QPen(pen.color(), lw))
    for marker, filled in _arrow_markers(path, lw, head, tail):
        painter.setBrush(QBrush(pen.color()) if filled else QBrush(Qt.BrushStyle.NoBrush))
        painter.drawPath(marker)
    painter.restore()


def dml_line_outline(
    path: QPainterPath,
    pen: QPen,
    head: dict[str, Any] | None = None,
    tail: dict[str, Any] | None = None,
) -> QPainterPath:
    """The area an undashed line along ``path`` covers together with its arrowheads."""
    stroker = QPainterPathStroker()
    stroker.setWidth(pen.widthF())
    stroker.setCapStyle(pen.capStyle())
    stroker.setJoinStyle(pen.joinStyle())
    stroker.setMiterLimit(pen.miterLimit())
    outline = stroker.createStroke(path).simplified()
    lw = max(1.0, pen.widthF())
    marker_stroker = QPainterPathStroker(QPen(pen.color(), lw))
    for marker, filled in _arrow_markers(path, lw, head, tail):
        outline = outline.united(marker_stroker.createStroke(marker))
        if filled:
            outline = outline.united(marker)
    return outline


def blur_qimage(img: QImage, radius_px: float) -> QImage:
    """Apply a fast Qt-native blur (headless-safe C++ implementation)."""
    rad = max(0, int(round(radius_px)))
    if rad <= 0 or img.isNull():
        return img

    from PySide6.QtWidgets import (
        QApplication,
        QGraphicsBlurEffect,
        QGraphicsPixmapItem,
        QGraphicsScene,
    )

    if QApplication.instance() is not None:
        scene = QGraphicsScene()
        item = QGraphicsPixmapItem(QPixmap.fromImage(img))
        eff = QGraphicsBlurEffect()
        eff.setBlurRadius(max(1.0, float(radius_px) * 1.5))
        eff.setBlurHints(QGraphicsBlurEffect.BlurHint.PerformanceHint)
        item.setGraphicsEffect(eff)
        scene.addItem(item)
        out = QImage(img.size(), QImage.Format.Format_ARGB32_Premultiplied)
        out.fill(Qt.GlobalColor.transparent)
        op = QPainter(out)
        rect = QRectF(0.0, 0.0, float(img.width()), float(img.height()))
        scene.render(op, rect, rect)
        op.end()
        return out

    # Fallback without QApplication: fast C++ smooth downscale-upscale approximation.
    factor = max(2, min(16, int(round(max(1.0, radius_px) * 0.75))))
    sw = max(1, img.width() // factor)
    sh = max(1, img.height() // factor)
    small = img.scaled(
        sw, sh, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation
    )
    return small.scaled(
        img.width(),
        img.height(),
        Qt.AspectRatioMode.IgnoreAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )


def paint_blurred_path_effect(
    painter: QPainter,
    path: QPainterPath,
    color: QColor,
    blur_px: float,
    offset_x: float = 0.0,
    offset_y: float = 0.0,
    *,
    is_open: bool = False,
    pen_width_px: float = 1.0,
    expand_px: float = 0.0,
    brush: QBrush | None = None,
) -> None:
    """Paint a blurred outer shadow or glow halo for ``path``.

    ``brush`` fills a closed path that is not expanded in place of ``color``.
    """
    fill = brush if brush is not None else QBrush(color)
    shifted = path.translated(offset_x, offset_y)
    if blur_px <= 0.6 and expand_px <= 0.1:
        painter.save()
        if is_open:
            painter.setPen(QPen(color, max(0.5, pen_width_px)))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(shifted)
        else:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(fill)
            painter.drawPath(shifted)
        painter.restore()
        return

    pad = math.ceil(blur_px * 2.0 + expand_px + pen_width_px + 4.0)
    br = shifted.boundingRect()
    if br.width() <= 0 and br.height() <= 0:
        return
    iw = max(4, int(math.ceil(br.width() + pad * 2)))
    ih = max(4, int(math.ceil(br.height() + pad * 2)))
    # Cap offscreen surface to avoid huge allocations on massive shapes
    if iw > 1600 or ih > 1600:
        painter.save()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(fill)
        painter.drawPath(shifted)
        painter.restore()
        return

    img = QImage(iw, ih, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    ip = QPainter(img)
    ip.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    ip.translate(pad - br.left(), pad - br.top())
    opacity = 1.0
    if expand_px > 0.1:
        # The rim lies half over the inside, so both are painted solid and made see-through
        # together (#1243).
        opacity, solid = color.alphaF(), QColor(color.rgb())
        pen_glow = QPen(
            solid,
            max(1.0, expand_px * 2.0),
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap,
            Qt.PenJoinStyle.RoundJoin,
        )
        ip.setPen(pen_glow)
        ip.setBrush(Qt.BrushStyle.NoBrush if is_open else QBrush(solid))
        ip.drawPath(shifted)
    elif is_open:
        ip.setPen(QPen(color, max(1.0, pen_width_px)))
        ip.setBrush(Qt.BrushStyle.NoBrush)
        ip.drawPath(shifted)
    else:
        ip.setPen(Qt.PenStyle.NoPen)
        ip.setBrush(fill)
        ip.drawPath(shifted)
    ip.end()

    blurred = blur_qimage(img, blur_px)
    painter.save()
    painter.setOpacity(painter.opacity() * opacity)
    painter.drawImage(QPointF(br.left() - pad, br.top() - pad), blurred)
    painter.restore()
