# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Drop shadows of the boxes of a chart: its title, its legend and the chart itself (#1262).

A shadow is that of ``shape_style.parse_effect_lst``, with its lengths in points.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QPainter, QPainterPath

from atboffice.drawing.dml_painter import paint_blurred_path_effect
from atboffice.drawing.shape_style import parse_effect_lst
from atboffice.drawing.text_effects_xml import effect_list_xml
from atboffice.vfs import etree as ET

#: The radius to blur with, as a share of ``blurRad``: Office's shadow fades over that length.
_BLUR_SHARE = 0.5


def read_shadow(box: ET.Element | None, theme: Mapping[str, str]) -> dict[str, Any] | None:
    """The outer shadow in the ``c:spPr`` of ``box``."""
    sp_pr = box.find("{*}spPr") if box is not None else None
    effects = parse_effect_lst(sp_pr, theme) if sp_pr is not None else None
    return dict(effects.outer_shadow) if effects is not None and effects.outer_shadow else None


def shadow_xml(shadow: Mapping[str, Any] | None) -> str:
    return effect_list_xml({"shadow": shadow}) if shadow else ""


def paint_shadow(
    painter: QPainter, shadow: Mapping[str, Any], rect: QRectF, px_per_pt: float
) -> None:
    """The soft shadow of a filled box ``rect``."""
    color = QColor(str(shadow.get("color") or "#000000"))
    color.setAlphaF(max(0.0, min(1.0, float(shadow.get("alpha", 0.35)))))
    turn = math.radians(float(shadow.get("angle", 45.0)))
    dist = float(shadow.get("dist", 0.0)) * px_per_pt
    path = QPainterPath()
    path.addRect(rect)
    paint_blurred_path_effect(
        painter,
        path,
        color,
        max(0.0, float(shadow.get("blur", 0.0))) * px_per_pt * _BLUR_SHARE,
        offset_x=math.cos(turn) * dist,
        offset_y=math.sin(turn) * dist,
    )


__all__ = ["paint_shadow", "read_shadow", "shadow_xml"]
