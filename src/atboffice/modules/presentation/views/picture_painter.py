# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Picture decoding and painting shared by the slide canvas and the slideshow renderer."""

from __future__ import annotations

import math
from functools import lru_cache
from typing import TYPE_CHECKING

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QImage,
    QPaintEngine,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)

from atboffice.modules.presentation.views.geometry_helper import (
    create_shape_path,
    flip_transform,
)
from atboffice.vfs.metafile import is_emf, is_wmf, render_metafile_to_image

if TYPE_CHECKING:
    from atboffice.drawing.picture_effects import PictureEffects
    from atboffice.modules.presentation.models.presentation import Presentation
    from atboffice.modules.presentation.models.shape import Shape

# Longest side, in pixels, a WMF/EMF picture is rasterized to (sharp when zoomed, bounded memory).
METAFILE_RASTER_MAX_PX = 2048


@lru_cache(maxsize=32)
def decode_picture_bytes(data: bytes) -> QImage | None:
    """Decode picture bytes, rasterizing WMF/EMF metafiles that Qt cannot read.

    Metafiles are recognized by content, not part name: PowerPoint files may store an
    EMF in a ``.wmf`` part. Returns None when the bytes cannot be decoded. Results are
    cached because the slideshow re-renders a slide for every animation frame.
    """
    qimg = QImage.fromData(data)
    if not qimg.isNull():
        return qimg
    if is_emf(data) or is_wmf(data):
        try:
            qimg = render_metafile_to_image(data, max_px=METAFILE_RASTER_MAX_PX)
        except Exception:  # a malformed metafile must never break painting
            return None
        if qimg is not None and not qimg.isNull():
            return qimg
    return None


def picture_bytes(shape: Shape, presentation: Presentation | None) -> bytes | None:
    """Return the poster frame or embedded picture bytes a shape displays."""
    m_item = shape.media_item
    if m_item and m_item.poster_bytes:
        return m_item.poster_bytes
    if shape.media and presentation:
        return presentation.props.get("_media_map", {}).get(shape.media)
    return None


def picture_target_rect(crop: dict[str, float] | None, w: float, h: float) -> QRectF:
    """Where the whole picture lands so its srcRect crop fills the frame.

    The visible fraction (1 - l - r, 1 - t - b) is stretched to the frame and the
    rest falls outside it (or, for negative crops, leaves padding inside it).
    """
    crop = crop if isinstance(crop, dict) else None
    if not crop:
        return QRectF(0.0, 0.0, w, h)
    cl = float(crop.get("l", 0.0) or 0.0)
    ct = float(crop.get("t", 0.0) or 0.0)
    cr = float(crop.get("r", 0.0) or 0.0)
    cb = float(crop.get("b", 0.0) or 0.0)
    vis_w = 1.0 - cl - cr
    vis_h = 1.0 - ct - cb
    if vis_w <= 0.001 or vis_h <= 0.001:
        return QRectF(0.0, 0.0, w, h)
    full_w = w / vis_w
    full_h = h / vis_h
    return QRectF(-cl * full_w, -ct * full_h, full_w, full_h)


def paint_picture(
    painter: QPainter,
    picture: QImage | QPixmap,
    shape: Shape,
    w: float,
    h: float,
    clip_path: QPainterPath | None = None,
) -> None:
    """Paint a decoded picture into (0, 0, w, h) with crop, flips & color adjustments."""
    painter.save()
    if clip_path is not None:
        painter.setClipPath(clip_path, Qt.ClipOperation.IntersectClip)
    painter.setTransform(flip_transform(w, h, shape.flip_h, shape.flip_v), True)
    painter.setClipRect(QRectF(0.0, 0.0, w, h), Qt.ClipOperation.IntersectClip)
    target = picture_target_rect(shape.crop, w, h)
    if getattr(shape, "clr_change", None):
        picture = with_transparent_color(picture, shape.clr_change)
    picture = apply_picture_adjustments(picture, shape)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    picture = shrunk_for(painter, picture, target)
    if isinstance(picture, QPixmap):
        painter.drawPixmap(target, picture, QRectF(picture.rect()))
    else:
        painter.drawImage(target, picture, QRectF(picture.rect()))
    painter.restore()


_SHRUNK_CACHE: dict[tuple[int, int, int], QImage | QPixmap] = {}
_SHRUNK_CACHE_BYTES = 64 * 1024 * 1024


def _byte_size(picture: QImage | QPixmap) -> int:
    return picture.width() * picture.height() * 4


def shrunk_for(painter: QPainter, picture: QImage | QPixmap, target: QRectF) -> QImage | QPixmap:
    """``picture`` averaged down to about the pixels ``target`` covers on the device (#916).

    The painter's smoothing reads four source pixels for each one it draws, so a picture
    shrunk to less than half, such as a rasterized control or a large logo, loses thin
    strokes. The result has at least the device's pixels, so nothing is enlarged.
    """
    engine = painter.paintEngine()
    if engine is None or engine.type() != QPaintEngine.Type.Raster:
        return picture  # printers and files keep the full picture
    xf = painter.deviceTransform()
    width = math.ceil(target.width() * math.hypot(xf.m11(), xf.m12()))
    height = math.ceil(target.height() * math.hypot(xf.m21(), xf.m22()))
    if width < 1 or height < 1:
        return picture
    if picture.width() <= 2 * width and picture.height() <= 2 * height:
        return picture
    width, height = min(width, picture.width()), min(height, picture.height())
    key = (picture.cacheKey(), width, height)
    small = _SHRUNK_CACHE.pop(key, None)
    if small is None:
        small = picture.scaled(
            width,
            height,
            Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        used = sum(_byte_size(entry) for entry in _SHRUNK_CACHE.values())
        while _SHRUNK_CACHE and used + _byte_size(small) > _SHRUNK_CACHE_BYTES:
            used -= _byte_size(_SHRUNK_CACHE.pop(next(iter(_SHRUNK_CACHE))))
    _SHRUNK_CACHE[key] = small  # last in, last out
    return small


_TRANSPARENT_CACHE: dict[tuple[int, str], QPixmap] = {}
_ADJUSTED_CACHE: dict[tuple[int, float, float, str, float], QImage] = {}


def apply_picture_adjustments(
    picture: QImage | QPixmap, shape: Shape | PictureEffects
) -> QImage | QPixmap:
    """Apply brightness, contrast, and color_mode (gray/bw/washout) with caching."""
    bright = float(getattr(shape, "brightness", 0.0) or 0.0)
    contrast = float(getattr(shape, "contrast", 0.0) or 0.0)
    mode = str(getattr(shape, "color_mode", "auto") or "auto").lower()
    if mode == "bi":
        mode = "bw"
    elif mode == "wash":
        mode = "washout"
    if abs(bright) < 1e-4 and abs(contrast) < 1e-4 and mode in ("auto", ""):
        return picture

    thresh = float(getattr(shape, "bilevel_thresh", 0.5)) if mode == "bw" else 0.5
    key = (picture.cacheKey(), round(bright, 3), round(contrast, 3), mode, thresh)
    cached = _ADJUSTED_CACHE.get(key)
    if cached is not None:
        return cached

    src = picture.toImage() if isinstance(picture, QPixmap) else picture
    img = src.convertToFormat(QImage.Format.Format_ARGB32)
    eff_b = max(-1.0, min(1.0, bright))
    eff_c = max(-1.0, min(1.0, contrast))
    if mode == "washout":
        eff_b = max(eff_b, 0.7) if abs(eff_b) < 1e-4 else min(1.0, eff_b + 0.5)
        eff_c = min(eff_c, -0.7) if abs(eff_c) < 1e-4 else max(-1.0, eff_c - 0.5)

    c_factor = (1.0 + eff_c) / (1.0 - min(0.95, eff_c)) if eff_c >= 0.0 else (1.0 + eff_c)
    b_offset = eff_b * 128.0
    lut = bytes(
        max(0, min(255, int(round((v - 128) * c_factor + 128 + b_offset)))) for v in range(256)
    )

    buf = bytearray(img.bits())
    if mode in ("gray", "bw"):
        b_ch = buf[0::4]
        g_ch = buf[1::4]
        r_ch = buf[2::4]
        if mode == "bw":
            cutoff = thresh * 255000.0
            gray = bytes(
                255 if (299 * r + 587 * g + 114 * b) >= cutoff else 0
                for b, g, r in zip(b_ch, g_ch, r_ch)
            )
        else:
            gray = bytes((299 * r + 587 * g + 114 * b) // 1000 for b, g, r in zip(b_ch, g_ch, r_ch))
        if abs(eff_b) >= 1e-4 or abs(eff_c) >= 1e-4:
            gray = gray.translate(lut)
        buf[0::4] = gray
        buf[1::4] = gray
        buf[2::4] = gray
    else:
        buf[0::4] = bytes(buf[0::4]).translate(lut)
        buf[1::4] = bytes(buf[1::4]).translate(lut)
        buf[2::4] = bytes(buf[2::4]).translate(lut)

    out = QImage(
        bytes(buf), img.width(), img.height(), img.bytesPerLine(), QImage.Format.Format_ARGB32
    ).copy()
    if len(_ADJUSTED_CACHE) > 32:
        _ADJUSTED_CACHE.clear()
    _ADJUSTED_CACHE[key] = out
    return out


def with_transparent_color(picture: QPixmap | QImage, color: str) -> QPixmap:
    """Copy of ``picture`` with every pixel of ``color`` made fully transparent."""
    key = (picture.cacheKey(), color.upper())
    cached = _TRANSPARENT_CACHE.get(key)
    if cached is not None:
        return cached
    pix = QPixmap(picture) if isinstance(picture, QPixmap) else QPixmap.fromImage(picture)
    mask = pix.createMaskFromColor(QColor(color), Qt.MaskMode.MaskInColor)
    pix.setMask(mask)
    if len(_TRANSPARENT_CACHE) > 32:
        _TRANSPARENT_CACHE.clear()
    _TRANSPARENT_CACHE[key] = pix
    return pix


def paint_missing_picture(painter: QPainter, w: float, h: float) -> None:
    """Paint the placeholder frame of a picture that is absent or cannot be decoded."""
    painter.setPen(QPen(QColor(200, 200, 200), 1.0, Qt.PenStyle.DashLine))
    painter.setBrush(QBrush(QColor(245, 245, 245)))
    painter.drawRect(QRectF(0.0, 0.0, w, h))


def paint_picture_shape(
    painter: QPainter,
    shape: Shape,
    rect: QRectF,
    presentation: Presentation,
    line_scale: float,
) -> bool:
    """Paint a picture or media poster into ``rect``; return False for any other shape.

    Used by the renderers that draw a whole slide in one pass (slideshow, thumbnails).
    """
    data = picture_bytes(shape, presentation)
    picture = decode_picture_bytes(data) if data else None
    if picture is None and shape.type != "image":
        return False

    w = max(1.0, rect.width())
    h = max(1.0, rect.height())
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    painter.translate(rect.topLeft())
    if shape.rot:
        painter.translate(w / 2.0, h / 2.0)
        painter.rotate(shape.rot)
        painter.translate(-w / 2.0, -h / 2.0)

    outline = flip_transform(w, h, shape.flip_h, shape.flip_v).map(
        create_shape_path(shape.geom, w, h, shape.adj, shape.custom_path)
    )
    if picture is None:
        paint_missing_picture(painter, w, h)
    else:
        clip_path = outline if shape.geom and shape.geom != "rect" else None
        paint_picture(painter, picture, shape, w, h, clip_path)

    if shape.line and shape.line.type != "none" and shape.line.width > 0:
        painter.setPen(QPen(QColor(shape.line.color), max(1.0, shape.line.width * line_scale)))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(outline)
    painter.restore()
    return True
