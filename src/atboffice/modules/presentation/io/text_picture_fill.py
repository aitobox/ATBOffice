# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Picture-filled text runs (``a:rPr/a:blipFill``).

Decorative titles often fill their glyphs with a picture (gold foil, a texture). The fill is
kept as its markup and the name of its picture, in ``TextRun.grad["pic"]``: whatever gives the
run another fill replaces ``grad`` and so drops the picture too (#1075). The gradient itself
holds the picture's colours, sampled in horizontal bands top to bottom, for places that
cannot paint the picture (#724).
"""

from __future__ import annotations

import copy
import logging
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from PySide6.QtGui import QColor, QImage

from atboffice.drawing.picture_tile import DEFAULT_TILE, clean_tile
from atboffice.modules.presentation.io.pptx_common import safe_float
from atboffice.vfs import etree as ET

logger = logging.getLogger(__name__)

_BANDS = 5
_NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
_NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_EMBED = f"{{{_NS_R}}}embed"


def _uses_a_part(node: ET.Element) -> bool:
    return any(str(key).startswith(f"{{{_NS_R}}}") for el in node.iter() for key in el.attrib)


def text_picture(blip_fill: ET.Element, media_path: str) -> dict[str, str]:
    """``a:blipFill`` as ``{"media", "xml"}``, free of the relationships of its slide."""
    fill = copy.deepcopy(blip_fill)
    blip = fill.find(f"{{{_NS_A}}}blip")
    if blip is not None:
        for key in [k for k in blip.attrib if str(k).startswith(f"{{{_NS_R}}}")]:
            del blip.attrib[key]
        # An extension may name another part, such as the SVG original.
        for ext in list(blip.iter(f"{{{_NS_A}}}ext")):
            parent = ext.getparent()
            if _uses_a_part(ext) and parent is not None:
                parent.remove(ext)
        for ext_lst in list(blip.findall(f"{{{_NS_A}}}extLst")):
            if len(ext_lst) == 0:
                blip.remove(ext_lst)
    return {"media": media_path, "xml": ET.tostring(fill, encoding="unicode", with_tail=False)}


def text_picture_to_xml(pic: dict[str, str], embed_rid: str) -> str:
    """The kept ``a:blipFill`` with its picture found under ``embed_rid``."""
    fill = ET.fromstring(pic["xml"])
    blip = fill.find(f"{{{_NS_A}}}blip")
    if blip is None:
        return ""
    blip.set(_EMBED, embed_rid)
    return str(ET.tostring(fill, encoding="unicode"))


@dataclass(frozen=True)
class PictureLayout:
    """How a kept ``a:blipFill`` lays out its picture."""

    alpha: float = 1.0
    #: Parts of the picture cut off at the left, top, right and bottom.
    crop: tuple[float, float, float, float] | None = None
    #: The ``a:tile`` attributes; None for a stretched picture.
    tile: dict[str, str] | None = None


@lru_cache(maxsize=64)
def picture_layout(xml: str) -> PictureLayout | None:
    """Read the markup of :func:`text_picture`; None when it is not readable."""
    try:
        fill = ET.fromstring(xml)
    except ET.ParseError:
        logger.warning("The picture fill of a text run cannot be read", exc_info=True)
        return None

    def part(value: str | None, default: float) -> float:
        return safe_float(value, default * 100000.0) / 100000.0

    mod = fill.find(f"{{{_NS_A}}}blip/{{{_NS_A}}}alphaModFix")
    src = fill.find(f"{{{_NS_A}}}srcRect")
    tile = fill.find(f"{{{_NS_A}}}tile")
    crop = None
    if src is not None and src.attrib:
        # Negative parts would add an empty edge; the picture is not cut there.
        left, top, right, bottom = (max(0.0, part(src.get(k), 0.0)) for k in "ltrb")
        crop = (left, top, right, bottom)
    return PictureLayout(
        alpha=1.0 if mod is None else max(0.0, min(1.0, part(mod.get("amt"), 1.0))),
        crop=crop,
        tile=None if tile is None else clean_tile({k: tile.get(k) for k in DEFAULT_TILE}),
    )


def picture_text_gradient(data: bytes | None) -> dict[str, Any] | None:
    """Return a run gradient (``{"stops", "ang"}``) sampled from picture bytes."""
    if not data:
        return None
    img = QImage.fromData(data)
    if img.isNull() or img.width() <= 0 or img.height() <= 0:
        logger.debug("Text picture fill could not be decoded; keeping the run colour")
        return None
    img = img.scaled(16, _BANDS * 4).convertToFormat(QImage.Format.Format_ARGB32)
    stops: list[list[Any]] = []
    rows_per_band = img.height() // _BANDS
    for band in range(_BANDS):
        r = g = b = n = 0
        for y in range(band * rows_per_band, (band + 1) * rows_per_band):
            for x in range(img.width()):
                c = img.pixelColor(x, y)
                if c.alpha() < 16:
                    continue
                r, g, b, n = r + c.red(), g + c.green(), b + c.blue(), n + 1
        if n:
            hex_color = QColor(r // n, g // n, b // n).name().upper()
            stops.append([band / (_BANDS - 1), hex_color])
    if not stops:
        return None
    if len(stops) == 1:
        stops.append([1.0, stops[0][1]])
        stops[0][0] = 0.0
    return {"stops": stops, "ang": 90.0}
