# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""How a VML ``v:textpath`` (WordArt, text watermark) bends and fills its shape (#1050, #1051).

Shapes name a ``v:shapetype``, whose ``o:spt`` tells the WordArt preset. The result is a plain
dict kept in ``ShapeItem.raw_data["vml_wordart"]``; the text and its font are in the story.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from typing import Any

from atboffice.drawing.dml import local_name
from atboffice.vfs import etree as ET

Attr = Callable[[ET.Element, str], str | None]

#: o:spt -> preset. Presets Quire has no edges for name the closest one it has.
WORDART_PRESETS: dict[int, str] = {
    136: "textPlain",
    137: "textStop",
    138: "textTriangle",
    139: "textTriangleInverted",
    140: "textChevron",
    141: "textChevronInverted",
    142: "textCircle",  # ring, inside
    143: "textCircle",  # ring, outside
    144: "textArchUp",
    145: "textArchDown",
    146: "textCircle",
    147: "textButton",
    148: "textArchUp",  # "pour": the letters are bent as well
    149: "textArchDown",
    150: "textCircle",
    151: "textButton",
    152: "textCurveUp",
    153: "textCurveDown",
    154: "textCascadeUp",
    155: "textCascadeDown",
    156: "textWave1",
    157: "textWave2",
    158: "textDoubleWave1",
    159: "textWave4",
    160: "textInflate",
    161: "textDeflate",
    162: "textInflateBottom",
    163: "textDeflateBottom",
    164: "textInflateTop",
    165: "textDeflateTop",
    166: "textDeflate",  # deflate and inflate in lines
    167: "textDeflate",
    168: "textFadeRight",
    169: "textFadeLeft",
    170: "textFadeUp",
    171: "textFadeDown",
    172: "textSlantUp",
    173: "textSlantDown",
    174: "textCanUp",
    175: "textCanDown",
}
#: Curves whose adjustment is an angle, in 65536ths of a degree. Others count to 21600.
_ANGLED = frozenset({144, 145, 146, 147})
_SPT_IN_ID = re.compile(r"_t(\d+)$")


def _flag(value: str | None) -> bool | None:
    return None if value is None else value.strip().lower() in ("t", "true", "1")


def _textpath(elem: ET.Element | None) -> ET.Element | None:
    if elem is None:
        return None
    return next((c for c in elem if local_name(c.tag) == "textpath"), None)


def preset_code(shape: ET.Element, shapetype: ET.Element | None, attr: Attr) -> int | None:
    """``o:spt`` of the shape or its type; Word's type ids end in the same number."""
    for elem in (shape, shapetype):
        raw = attr(elem, "spt") if elem is not None else None
        if raw:
            try:
                return int(float(raw))
            except ValueError:
                continue
    match = _SPT_IN_ID.search(attr(shape, "type") or "")
    return int(match[1]) if match else None


def _adjustment(code: int, raw: str | None) -> float | None:
    """The first ``adj`` value as an angle in 60000ths of a degree, or a part of the box."""
    try:
        value = float((raw or "").split(",")[0])
    except ValueError:
        return None
    if code in _ANGLED:
        return value / 65536.0 % 360.0 * 60000.0
    return value / 21600.0 if 0.0 <= value <= 21600.0 else None


def parse_textpath_fit(
    shape: ET.Element, shapetypes: Mapping[str, ET.Element], attr: Attr
) -> dict[str, Any] | None:
    """Preset, adjustment and trimming of a text path that fills its shape, else None."""
    shapetype = shapetypes.get((attr(shape, "type") or "").lstrip("#"))
    code = preset_code(shape, shapetype, attr)
    preset = WORDART_PRESETS.get(code) if code is not None else None
    if code is None or preset is None:
        return None
    paths = [p for p in (_textpath(shape), _textpath(shapetype)) if p is not None]

    def flag(name: str) -> bool | None:
        return next((f for p in paths if (f := _flag(attr(p, name))) is not None), None)

    # Every WordArt type of Office fits its text; only the shape itself can say otherwise.
    if flag("fitshape") is False:
        return None
    raw_adj = attr(shape, "adj")
    if raw_adj is None and shapetype is not None:
        raw_adj = attr(shapetype, "adj")
    return {"preset": preset, "adj": _adjustment(code, raw_adj), "trim": bool(flag("trim"))}


__all__ = ["WORDART_PRESETS", "parse_textpath_fit", "preset_code"]
