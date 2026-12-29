# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The picture or texture behind a chart (``c:chartSpace/c:spPr/a:blipFill``, #1214).

A chart keeps it as ``{"t": "img", "src": data URI}`` with the ``a:tile`` attributes in
``tile``, or the ``a:fillRect`` insets in ``rect`` for a stretched picture, and the opacity
in ``a`` when it is see-through. The picture itself travels with the chart, which has no
access to the media of its file.
"""

from __future__ import annotations

import base64
from collections.abc import Callable
from functools import lru_cache
from typing import Any

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QImage, QPainter, QPixmap

from atboffice.drawing.picture_tile import DEFAULT_TILE, clean_tile, percentage
from atboffice.drawing.picture_tile_painter import natural_size_pt, tile_brush
from atboffice.modules.presentation.chart.renderers.common import PX_PER_PT
from atboffice.modules.presentation.io.data_uri import decode_data_uri, image_content_type
from atboffice.modules.presentation.io.xml_utils import NS_R, fill_to_xml
from atboffice.modules.presentation.models.shape import Fill
from atboffice.vfs import etree as ET

#: The bytes and the file extension of the picture a relationship id of the chart names.
PictureOf = Callable[[str], "tuple[bytes, str] | None"]

_SIDES = ("l", "t", "r", "b")


def is_picture(spec: dict[str, Any] | None) -> bool:
    return bool(spec) and (spec or {}).get("t") == "img"


def read_picture_fill(
    sp_pr: ET.Element | None, ns: dict[str, str], picture_of: PictureOf
) -> dict[str, Any] | None:
    """The picture fill of a ``c:spPr``; None without one, or when its picture is missing."""
    fill = sp_pr.find("a:blipFill", ns) if sp_pr is not None else None
    blip = fill.find("a:blip", ns) if fill is not None else None
    if fill is None or blip is None:
        return None
    picture = picture_of(blip.get(f"{{{NS_R}}}embed") or "")
    if picture is None:
        return None
    data, ext = picture
    encoded = base64.b64encode(data).decode("ascii")
    spec: dict[str, Any] = {"t": "img", "src": f"data:{image_content_type(ext)};base64,{encoded}"}
    opacity = blip.find("a:alphaModFix", ns)
    if opacity is not None:
        amount = percentage(opacity.get("amt", "100000"), 100000.0) / 100000.0
        spec["a"] = max(0.0, min(1.0, amount))
    tile = fill.find("a:tile", ns)
    if tile is not None:
        spec["tile"] = clean_tile({name: tile.get(name) for name in DEFAULT_TILE})
        return spec
    rect = fill.find("a:stretch/a:fillRect", ns)
    insets = (
        [percentage(rect.get(s, "0"), 0.0) / 100000.0 for s in _SIDES] if rect is not None else []
    )
    if any(insets):
        spec["rect"] = insets
    return spec


def picture_fill_xml(spec: dict[str, Any], rid: str) -> str:
    """``<a:blipFill>`` of ``spec`` with the picture that relationship ``rid`` names."""
    tile = spec.get("tile")
    fill = Fill.image_fill(rid, tile=tile is not None)
    fill.alpha = float(spec.get("a", 1.0))
    fill.tile_attrs = tile
    rect = spec.get("rect")
    if rect:
        fill.fill_to_rect = (float(rect[0]), float(rect[1]), float(rect[2]), float(rect[3]))
    return fill_to_xml(fill, embed_rid=rid)


@lru_cache(maxsize=16)
def _decoded(src: str) -> QImage | None:
    decoded = decode_data_uri(src)
    image = QImage.fromData(decoded[0]) if decoded is not None else QImage()
    return None if image.isNull() else image


def paint_picture_fill(painter: QPainter, spec: dict[str, Any], rect: QRectF) -> None:
    """Paint the picture over ``rect``, where a unit is a chart pixel (:data:`PX_PER_PT`)."""
    image = _decoded(str(spec.get("src") or ""))
    if image is None:
        return
    painter.save()
    try:
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.setOpacity(painter.opacity() * float(spec.get("a", 1.0)))
        # Tiles are measured in points.
        painter.scale(PX_PER_PT, PX_PER_PT)
        box = QRectF(rect.topLeft() / PX_PER_PT, rect.size() / PX_PER_PT)
        if spec.get("tile") is not None:
            pix = QPixmap.fromImage(image)
            painter.fillRect(box, tile_brush(pix, natural_size_pt(image), box, spec["tile"]))
            return
        left, top, right, bottom = spec.get("rect") or (0.0, 0.0, 0.0, 0.0)
        across, down = box.width(), box.height()
        target = box.adjusted(left * across, top * down, -right * across, -bottom * down)
        painter.setClipRect(box, Qt.ClipOperation.IntersectClip)
        painter.drawImage(target, image)
    finally:
        painter.restore()


__all__ = ["PictureOf", "is_picture", "paint_picture_fill", "picture_fill_xml", "read_picture_fill"]
