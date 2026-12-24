# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Wrap outlines for tight and through text wrapping (#567).

When a picture or shape is switched to Tight or Through, Word traces the outline
of what is visible in it, so text follows its edges instead of its bounding box.
Pictures are traced from their transparency, shapes from their geometry. The
outline is a ``wp:wrapPolygon``: (x, y) fractions of the object's extent.
"""

from __future__ import annotations

import logging
from typing import Any

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QTransform

from atboffice.modules.writer.models.drawing import WrapMode
from atboffice.modules.writer.views.outline_trace import trace

logger = logging.getLogger(__name__)

RECTANGLE: list[tuple[float, float]] = [(0.0, 0.0), (0.0, 1.0), (1.0, 1.0), (1.0, 0.0), (0.0, 0.0)]
_TRACE_PX = 128  # longest side of the image the outline is traced on
_BANDS = 24  # horizontal bands of the outline
_GRID = 48  # cells along the longest side of a concave outline
_SAMPLES = 3  # pixels looked at per cell, each way
_ALPHA_MIN = 32  # pixels more transparent than this do not push text away


def outline_from_image(image: QImage, bands: int = _BANDS) -> list[tuple[float, float]] | None:
    """Outline of the opaque part of ``image``, or None when nothing is opaque.

    Each horizontal band contributes its leftmost and rightmost opaque pixel, so the
    outline follows the left edge down and the right edge back up.
    """
    if image.isNull() or image.width() <= 0 or image.height() <= 0:
        return None
    img = image
    if max(img.width(), img.height()) > _TRACE_PX:
        img = img.scaled(
            _TRACE_PX,
            _TRACE_PX,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.FastTransformation,
        )
    img = img.convertToFormat(QImage.Format.Format_ARGB32)
    w, h = img.width(), img.height()
    bands = max(1, min(bands, h))
    lefts: list[tuple[float, float, float]] = []  # (left, top, bottom) fractions
    rights: list[tuple[float, float, float]] = []
    for b in range(bands):
        y0 = b * h // bands
        y1 = max(y0 + 1, (b + 1) * h // bands)
        lo, hi = w, -1
        for y in range(y0, y1):
            for x in range(w):
                if QColor.fromRgba(img.pixel(x, y)).alpha() >= _ALPHA_MIN:
                    lo = min(lo, x)
                    break
            for x in range(w - 1, -1, -1):
                if QColor.fromRgba(img.pixel(x, y)).alpha() >= _ALPHA_MIN:
                    hi = max(hi, x + 1)
                    break
        if hi < 0:
            continue
        lefts.append((lo / w, y0 / h, y1 / h))
        rights.append((hi / w, y0 / h, y1 / h))
    if not lefts:
        return None
    poly: list[tuple[float, float]] = []
    for x, top, bottom in lefts:
        poly.extend(((x, top), (x, bottom)))
    for x, top, bottom in reversed(rights):
        poly.extend(((x, bottom), (x, top)))
    poly.append(poly[0])
    return [(round(x, 4), round(y, 4)) for x, y in poly]


def concave_outline(image: QImage) -> list[tuple[float, float]] | None:
    """Outline of the opaque part of ``image`` with its bays and openings (#937).

    Text wrapped *through* an object runs into these. None when nothing is opaque.
    """
    if image.isNull() or image.width() <= 0 or image.height() <= 0:
        return None
    scale = _GRID / max(image.width(), image.height())
    cols = max(1, round(image.width() * scale))
    rows = max(1, round(image.height() * scale))
    fine = image.scaled(
        cols * _SAMPLES,
        rows * _SAMPLES,
        Qt.AspectRatioMode.IgnoreAspectRatio,
        Qt.TransformationMode.FastTransformation,
    ).convertToFormat(QImage.Format.Format_Alpha8)
    data, stride = bytes(fine.constBits()), fine.bytesPerLine()
    cells = {
        (x // _SAMPLES, y // _SAMPLES)
        for y in range(fine.height())
        for x in range(fine.width())
        if data[y * stride + x] >= _ALPHA_MIN
    }
    if not cells:
        return None
    points = [(round(x / cols, 4), round(y / rows, 4)) for x, y in trace(cells)]
    return [*points, points[0]] if len(points) >= 3 else None


def _shape_image(item: Any) -> QImage | None:
    from atboffice.modules.presentation.views.geometry_helper import create_shape_path

    w = max(1.0, float(getattr(item, "width", 0.0) or 0.0))
    h = max(1.0, float(getattr(item, "height", 0.0) or 0.0))
    scale = _TRACE_PX / max(w, h)
    pw, ph = max(1, round(w * scale)), max(1, round(h * scale))
    path = create_shape_path(
        getattr(item, "geometry", "rect") or "rect",
        float(pw),
        float(ph),
        getattr(item, "adjustments", None) or None,
        getattr(item, "custom_path", None),
    )
    image = QImage(pw, ph, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("black"))
    painter.drawPath(path)
    painter.end()
    return image


def auto_wrap_polygon(
    canvas: Any, item: Any, mode: WrapMode = WrapMode.TIGHT
) -> list[tuple[float, float]]:
    """The wrap outline Word would generate for ``item``; the rectangle if none.

    Only text wrapped *through* the object can use bays and openings in it, so only that
    ``mode`` gets them.
    """
    try:
        image: QImage | None = None
        if getattr(item, "geometry", None) and not getattr(item, "image_part", ""):
            image = _shape_image(item)
        else:
            resolve = getattr(canvas, "_resolve_pixmap", None)
            pixmap = resolve(item) if callable(resolve) else None
            if pixmap is not None and not pixmap.isNull():
                image = pixmap.toImage()
                crop = getattr(item, "crop", None)
                if crop is not None:
                    cw, ch = image.width(), image.height()
                    left = max(0.0, float(getattr(crop, "left", 0.0) or 0.0))
                    top = max(0.0, float(getattr(crop, "top", 0.0) or 0.0))
                    right = max(0.0, float(getattr(crop, "right", 0.0) or 0.0))
                    bottom = max(0.0, float(getattr(crop, "bottom", 0.0) or 0.0))
                    rect = QRectF(
                        cw * left,
                        ch * top,
                        cw * max(0.01, 1.0 - left - right),
                        ch * max(0.01, 1.0 - top - bottom),
                    ).toRect()
                    image = image.copy(rect)
                flip_h = bool(getattr(item, "flip_h", False))
                flip_v = bool(getattr(item, "flip_v", False))
                if flip_h or flip_v:  # the outline follows the picture as it is drawn
                    image = image.transformed(
                        QTransform.fromScale(-1.0 if flip_h else 1.0, -1.0 if flip_v else 1.0)
                    )
        if image is not None:
            follow = concave_outline if mode is WrapMode.THROUGH else outline_from_image
            poly = follow(image)
            if poly:
                return poly
    except Exception:
        logger.warning("Could not trace a wrap outline; using the rectangle", exc_info=True)
    return list(RECTANGLE)
