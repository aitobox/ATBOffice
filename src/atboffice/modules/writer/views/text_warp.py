# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""DrawingML WordArt of Quire: text bent by the ``a:prstTxWarp`` of its box (#1247).

The outlines come from the engine Lectern uses. All text has the look of its first letters.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from PySide6.QtCore import QRectF
from PySide6.QtGui import QFont, QPainter, QPainterPath

from atboffice.drawing.text_painter import paint_text_path, scaled_solid
from atboffice.modules.common.wordart_arcs import DEFAULT_ARC_ADJ, follow_path_lines
from atboffice.modules.common.wordart_textpath import (
    WARPED_PRESETS,
    box_adjustment,
    fitted_text_path,
    textpath_font,
)
from atboffice.modules.writer.layout.portions import PortionType
from atboffice.modules.writer.layout.shape_text import layout_shape_text
from atboffice.modules.writer.models.document import Paragraph
from atboffice.modules.writer.models.drawing import ShapeItem
from atboffice.utils.font_registry import document_font_families

# The lengths among the settings of a text effect.
_EFFECT_LENGTHS = ("width", "blur", "dist", "rad")
# Word makes glows and shadows smaller with the letters. Measured at 11 points (#1136): 0.275 of
# the radius and the distance in the file. Shadows and reflections are blurred less than
# their radius says.
_FULL_EFFECT_SIZE = 40.0
_EFFECT_BLUR = 0.4


def scaled_effects(text_fx: Mapping[str, Any], scale: float, font_size: float) -> dict[str, Any]:
    """The w14 effects of letters with their lengths in device units, ``scale`` to a point."""
    size = min(1.0, float(font_size or _FULL_EFFECT_SIZE) / _FULL_EFFECT_SIZE)
    scaled: dict[str, Any] = {}
    for name, effect in text_fx.items():
        if name in ("line", "shadow", "glow", "reflection"):
            part = size if name in ("shadow", "glow") else 1.0
            lengths = {k: effect[k] * scale * part for k in _EFFECT_LENGTHS if k in effect}
            effect = {**effect, **lengths}
        elif name == "solid":
            effect = scaled_solid(effect, scale)
        if name in ("shadow", "reflection"):
            effect["blur"] *= _EFFECT_BLUR
        elif name == "line":
            effect["under"] = True  # the letters stay as clear as without it (#1135)
        scaled[name] = effect
    return scaled


def paint_warped_text(
    painter: QPainter, shape: ShapeItem, rect: QRectF, scale: float, doc: Any = None
) -> bool:
    """Draw the text of ``shape`` along its warp; False when it is to be drawn as plain text.

    That is the text of a shape without a warp there is a geometry for, and text that holds
    a table, a picture or tracked changes or runs from top to bottom.
    """
    raw = getattr(shape, "raw_data", None)
    spec = raw.get("dml_text_warp") if isinstance(raw, dict) else None
    if not isinstance(spec, dict) or spec["preset"] not in WARPED_PRESETS or shape.story is None:
        return False
    if (getattr(shape, "text_dir", "horz") or "horz") != "horz":
        return False
    if not all(isinstance(block, Paragraph) for block in shape.story.blocks):
        return False
    # Laid out, the letters have the font and the colour of their styles, and text that is
    # hidden is left out.
    blocks = layout_shape_text(shape, doc)
    portions = [portion for block in blocks for portion in block.layout.portions]
    if any(p.type == PortionType.GRAPHIC or p.revised for p in portions):
        return False  # pictures cannot be bent, and tracked changes are to be seen
    lines: list[str] = []
    before: Any = None
    broken = False
    for block in blocks:
        written = "".join(
            p.text if p.type in (PortionType.TEXT, PortionType.BLANK) else " " * bool(p.width)
            for p in block.layout.portions
            if p.type != PortionType.MARK
        )
        if lines and block.para is before and not broken:
            lines[-1] += written
        else:
            lines.append(written)
        before = block.para
        broken = any(p.type == PortionType.BREAK for p in block.layout.portions)
    shown = [p for p in portions if p.type == PortionType.TEXT and p.text.strip()]
    if not shown:
        return False
    line, look = blocks[0].layout, shown[0]
    text = "\n".join(lines)
    align = {"center": "ctr", "right": "r", "end": "r"}.get(line.jc, "l")
    preset, guides = str(spec["preset"]), spec["guides"]
    left, top, right, bottom = (inset * scale for inset in shape.insets)
    if preset in DEFAULT_ARC_ADJ:
        font = QFont()
        font.setFamilies(document_font_families(look.font_family))
        font.setBold(bool(look.bold))
        font.setItalic(bool(look.italic))
        path = QPainterPath()
        for piece in follow_path_lines(
            text.split("\n"),
            font,
            look.font_size * scale,
            preset,
            rect.adjusted(left, top, -right, -bottom),
            guides,
            align,
        ):
            path.addPath(piece)
    else:
        path = fitted_text_path(
            text,
            textpath_font(look.font_family, bold=bool(look.bold), italic=bool(look.italic)),
            rect,
            preset,
            adj=box_adjustment(preset, guides),
            trim=True,
            align=align,
            block=True,
        )
    color = look.color if look.color not in (None, "", "auto") else "000000"
    effects = scaled_effects(look.text_fx or {}, scale, look.font_size)
    paint_text_path(painter, path, effects, f"#{str(color).lstrip('#')}")
    return True


__all__ = ["paint_warped_text", "scaled_effects"]
