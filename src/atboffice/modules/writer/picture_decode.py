# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Reading picture bytes: the format to store them in and their natural size (#566)."""

from __future__ import annotations

import logging
import struct
from dataclasses import dataclass

from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QImage

logger = logging.getLogger(__name__)

_DEFAULT_DPI = 96.0
# Vector pictures Word cannot read as a plain blip are stored as PNG at this scale.
_SVG_RASTER_SCALE = 2.0


@dataclass
class DecodedPicture:
    """Encoded bytes to store and the picture's natural size in points."""

    data: bytes
    ext: str
    width_pt: float
    height_pt: float


def _image_dpi(dots_per_meter: int) -> float:
    dpi = dots_per_meter * 0.0254
    return dpi if 10.0 <= dpi <= 10000.0 else _DEFAULT_DPI


def _metafile_size_pt(data: bytes) -> tuple[str, float, float] | None:
    """``(kind, width, height)`` in points from an EMF frame or a placeable WMF header."""
    from atboffice.vfs.metafile import is_emf, is_wmf

    if is_emf(data):
        left, top, right, bottom = struct.unpack_from("<iiii", data, 24)  # 0.01 mm
        w_mm, h_mm = (right - left) / 100.0, (bottom - top) / 100.0
        if w_mm <= 0 or h_mm <= 0:
            l_px, t_px, r_px, b_px = struct.unpack_from("<iiii", data, 8)
            w_mm, h_mm = (r_px - l_px + 1) * 25.4 / 96.0, (b_px - t_px + 1) * 25.4 / 96.0
        if w_mm > 0 and h_mm > 0:
            return "emf", w_mm * 72.0 / 25.4, h_mm * 72.0 / 25.4
        return None
    if is_wmf(data):
        from atboffice.vfs.metafile.wmf_parser import WMFParser

        metrics = WMFParser.get_bounds_and_metrics(data)
        if metrics is None:
            return None
        (left, top, right, bottom), inch = metrics[0], metrics[1] or 1440
        w, h = abs(right - left), abs(bottom - top)
        if w > 0 and h > 0:
            return "wmf", w * 72.0 / inch, h * 72.0 / inch
    return None


def _png_bytes(image: QImage) -> bytes | None:
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    if not image.save(buf, "PNG"):
        return None
    return bytes(buf.data())


def _decode_svg(data: bytes) -> DecodedPicture | None:
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QPainter
    from PySide6.QtSvg import QSvgRenderer

    renderer = QSvgRenderer(data)
    if not renderer.isValid():
        return None
    size = renderer.defaultSize()
    if size.width() <= 0 or size.height() <= 0:
        return None
    w_px = max(1, round(size.width() * _SVG_RASTER_SCALE))
    h_px = max(1, round(size.height() * _SVG_RASTER_SCALE))
    image = QImage(w_px, h_px, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(0)
    painter = QPainter(image)
    renderer.render(painter, QRectF(0, 0, w_px, h_px))
    painter.end()
    png = _png_bytes(image)
    if png is None:
        return None
    # SVG user units are CSS pixels (96 per inch).
    return DecodedPicture(png, "png", size.width() * 0.75, size.height() * 0.75)


def decode_picture(data: bytes, ext: str) -> DecodedPicture | None:
    """Decode picture bytes, or None when they are not a picture Quire can show."""
    if not data:
        return None
    ext = (ext or "png").lower().lstrip(".")
    if ext == "jpeg":
        ext = "jpg"
    if ext == "tiff":
        ext = "tif"
    head = data[:512].lstrip().lower()
    if ext in ("svg", "svgz") or head.startswith(b"<svg") or b"<svg" in head:
        try:
            return _decode_svg(data)
        except Exception:
            logger.warning("Could not render SVG picture", exc_info=True)
            return None
    meta = _metafile_size_pt(data)
    if meta is not None:
        kind, w_pt, h_pt = meta
        return DecodedPicture(data, kind, w_pt, h_pt)
    image = QImage()
    if not image.loadFromData(data) or image.isNull():
        return None
    w_pt = image.width() * 72.0 / _image_dpi(image.dotsPerMeterX())
    h_pt = image.height() * 72.0 / _image_dpi(image.dotsPerMeterY())
    if ext in ("emf", "wmf", "svg", "svgz", ""):
        ext = "png"
    return DecodedPicture(data, ext, w_pt, h_pt)
