# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Sizing and naming of pictures inserted or pasted into a Quire document (#566).

Word sizes a new picture from its own resolution and then shrinks it, keeping its
aspect ratio, to fit the column, table cell or text box the caret is in and the
height of the page body. Every new picture gets a media part name of its own, so
two pasted pictures never share a cached pixmap or a saved part.
"""

from __future__ import annotations

import logging
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QImage

from atboffice.modules.writer.layout.table_layout import iter_table_paragraph_cells
from atboffice.modules.writer.models.document import info, reindex

logger = logging.getLogger(__name__)

_DEFAULT_DPI = 96.0
_MIN_SIDE_PT = 36.0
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


def insertion_area(canvas: Any) -> tuple[float, float]:
    """Width and height (points) a new picture may take at the caret.

    The width is that of the column, table cell (less its margins) or text box the
    caret is in; the height is that of the page body.
    """
    doc = canvas.doc
    sect = doc.sect
    max_w = sect.pg_w - sect.ml - sect.mr - float(getattr(sect, "gutter", 0.0) or 0.0)
    max_h = sect.pg_h - sect.mt - sect.mb
    pos = getattr(getattr(canvas, "controller", None), "pos", None)
    pid = getattr(pos, "para_id", None)
    owner = None
    if pid is not None:
        entry = info(doc, pid)
        owner = entry.get("owner") if entry else None
    pagination = getattr(canvas, "pagination", None)
    pages = getattr(pagination, "pages", None) or []
    if pid is not None and owner is None:
        for page in pages:
            for region in page.regions:
                for col in region.columns:
                    for frag in col.fragments:
                        if frag.paragraph is not None and frag.paragraph.id == pid:
                            return max(_MIN_SIDE_PT, col.width), max(_MIN_SIDE_PT, page.body_height)
                        if frag.table_layout is None:
                            continue
                        for para, _lay, _top, _x, inner_w in iter_table_paragraph_cells(
                            frag.table_layout, 0.0, 0.0
                        ):
                            if para.id == pid:
                                return (
                                    max(_MIN_SIDE_PT, inner_w),
                                    max(_MIN_SIDE_PT, page.body_height),
                                )
        if pages:
            max_h = pages[0].body_height
    if owner is not None:
        width = float(getattr(owner, "width", 0.0) or 0.0)
        insets = getattr(owner, "insets", None) or getattr(owner, "inset", None)
        if isinstance(insets, (tuple, list)) and len(insets) == 4:
            width -= float(insets[0]) + float(insets[2])
        if width > 0:
            max_w = width
    return max(_MIN_SIDE_PT, max_w), max(_MIN_SIDE_PT, max_h)


def fit_size(width: float, height: float, max_w: float, max_h: float) -> tuple[float, float]:
    """Shrink ``width`` x ``height`` to fit ``max_w`` x ``max_h``, keeping its shape."""
    if width <= 0 or height <= 0:
        return width, height
    scale = min(1.0, max_w / width, max_h / height)
    return width * scale, height * scale


def _used_media_parts(canvas: Any) -> set[str]:
    doc = canvas.doc
    used: set[str] = set()

    def visit(item: Any) -> None:
        part = getattr(item, "image_part", "") or ""
        if part:
            used.add(part.lstrip("/").lower())
        for child in getattr(item, "children", None) or ():
            child_item = getattr(child, "item", None)
            if child_item is not None:
                visit(child_item)

    for entry in reindex(doc).values():
        for run in entry["p"].runs:
            visit(run)
    for key in getattr(canvas, "_pixmap_cache", {}) or {}:
        if isinstance(key, str):
            used.add(key.lstrip("/").lower())
    return used


def unique_media_part(canvas: Any, name: str, ext: str) -> str:
    """A ``media/...`` part name no picture in the document or its package uses."""
    stem = "".join(ch for ch in Path(name).stem if ch.isalnum() or ch in "-_") or "picture"
    used = _used_media_parts(canvas)
    pkg = getattr(canvas.doc, "_source_pkg", None) or canvas.doc.keep.get("source_pkg")

    def taken(part: str) -> bool:
        if part.lower() in used:
            return True
        if pkg is not None and hasattr(pkg, "has_part"):
            try:
                return bool(pkg.has_part(f"word/{part}"))
            except Exception:
                logger.debug("Could not look up package part %s", part, exc_info=True)
        return False

    part = f"media/{stem}.{ext}"
    n = 1
    while taken(part):
        n += 1
        part = f"media/{stem}{n}.{ext}"
    return part
