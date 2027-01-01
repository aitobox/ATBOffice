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
from pathlib import Path
from typing import Any

from atboffice.modules.writer.layout.table_layout import iter_table_paragraph_cells
from atboffice.modules.writer.models.document import info, reindex
from atboffice.modules.writer.picture_decode import DecodedPicture, decode_picture

logger = logging.getLogger(__name__)

_MIN_SIDE_PT = 36.0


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


def make_picture_item(canvas: Any, data: bytes, name: str, ext: str = "png") -> Any | None:
    """An inline PictureItem for encoded image bytes, sized like Word does.

    The picture takes its size from its own resolution, then shrinks to fit the
    column, table cell or text box at the caret and the page body height. It gets
    a media part name no other picture uses. Returns None when ``data`` is not a
    picture Quire can decode (raster, EMF, WMF or SVG).
    """
    from atboffice.modules.writer.models.drawing import PictureItem

    decoded = decode_picture(data, ext)
    if decoded is None:
        return None
    max_w, max_h = insertion_area(canvas)
    w_pt, h_pt = fit_size(decoded.width_pt, decoded.height_pt, max_w, max_h)
    part = unique_media_part(canvas, name, decoded.ext)
    stem = Path(name).stem or "picture"
    pic = PictureItem(
        name=name,
        width=w_pt,
        height=h_pt,
        raw_data={"bytes": decoded.data, "ext": decoded.ext},
        image_part=part,
        alt_text=stem,
    )
    pic.natural_width, pic.natural_height = w_pt, h_pt
    return pic


def insert_picture_bytes(canvas: Any, data: bytes, name: str, ext: str = "png") -> bool:
    """Insert an inline picture from encoded image bytes, scaled to fit the text width."""
    pic = make_picture_item(canvas, data, name, ext)
    if pic is None:
        return False
    return _insert_picture_item(canvas, pic)


def _insert_picture_item(canvas: Any, pic: Any) -> bool:
    from atboffice.modules.writer.views import doc_actions

    if canvas.refuses_edit():
        return False
    with canvas.controller.edit_scope("插入图片"):
        doc_actions.insert_items(canvas, [pic])
    canvas.refresh_layout()
    return True


__all__ = [
    "DecodedPicture",
    "decode_picture",
    "fit_size",
    "insert_picture_bytes",
    "insertion_area",
    "make_picture_item",
    "unique_media_part",
]
