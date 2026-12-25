# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Outline, shadow, glow and reflection of a chart's title (#970).

``ChartData.title_tx["effects"]`` holds them as ``FloatingObject.text_effects`` does, with
the outline's width in points. A title that only has a shadow keeps it as ``"shadow"``.
"""

from __future__ import annotations

import html
import math
from collections.abc import Mapping
from typing import Any

from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QFont, QFontMetricsF, QPainter, QPainterPath

from atboffice.drawing.dml import child, first_color, theme_map
from atboffice.drawing.shape_style import parse_effect_lst
from atboffice.drawing.text_effects_xml import EMU_PER_PT, effect_list_xml, parse_reflection


def title_effects(props: Mapping[str, Any]) -> dict[str, Any]:
    """The effects of a title, a plain shadow included."""
    if "effects" in props:
        return dict(props["effects"] or {})
    shadow = props.get("shadow")
    if not isinstance(shadow, Mapping):
        return {}
    dx, dy = float(shadow.get("dx", 0.0)), float(shadow.get("dy", 0.0))
    return {
        "shadow": {
            "dist": math.hypot(dx, dy),
            "angle": math.degrees(math.atan2(dy, dx)) % 360.0,
            "blur": float(shadow.get("blur", 0.0)),
            "color": shadow.get("color", "#000000"),
            "alpha": float(shadow.get("alpha", 0.4)),
        }
    }


def parse_title_effects(r_pr: Any, theme: dict[str, str] | None) -> dict[str, Any] | None:
    """The effects of a run; None when it has none but perhaps a shadow."""
    colors = theme or theme_map(None)
    out: dict[str, Any] = {}
    ln = child(r_pr, "ln")
    color = first_color(child(ln, "solidFill"), colors) if ln is not None else None
    if ln is not None and color is not None:
        try:
            width = int(ln.get("w", "9525")) / EMU_PER_PT
        except ValueError:
            width = 0.75
        out["line"] = {"color": color[0], "alpha": color[1], "width": width}
    effects = parse_effect_lst(r_pr, colors)
    if effects is not None and effects.glow is not None:
        out["glow"] = dict(effects.glow)
    if reflection := parse_reflection(child(r_pr, "effectLst")):
        out["reflection"] = reflection
    if out and effects is not None and effects.outer_shadow is not None:
        out["shadow"] = dict(effects.outer_shadow)
    return out or None


def title_run_xml(props: Mapping[str, Any]) -> str:
    """The children of the title's ``a:rPr``: outline, colour and effects."""
    out = ""
    effects = title_effects(props)
    if line := effects.get("line"):
        alpha = float(line.get("alpha", 1.0))
        inner = f'<a:alpha val="{round(alpha * 100000)}"/>' if alpha < 1.0 else ""
        out += (
            f'<a:ln w="{round(float(line["width"]) * EMU_PER_PT)}"><a:solidFill>'
            f"{_srgb(line['color'], inner)}</a:solidFill></a:ln>"
        )
    color = str(props.get("color") or "")
    if color.startswith("#"):
        out += f"<a:solidFill>{_srgb(color)}</a:solidFill>"
    return out + effect_list_xml(effects)


def _srgb(color: Any, inner: str = "") -> str:
    value = html.escape(str(color).lstrip("#")[:6].upper())
    return f'<a:srgbClr val="{value}">{inner}</a:srgbClr>'


def paint_title(
    painter: QPainter,
    lines: list[str],
    font: QFont,
    rect: QRectF,
    color: str,
    effects: Mapping[str, Any],
    px_per_pt: float,
) -> None:
    """Draw the centred ``lines`` of a title with its effects."""
    from atboffice.drawing.text_painter import paint_text_path

    fm = QFontMetricsF(font)
    path = QPainterPath()
    baseline = rect.center().y() - fm.lineSpacing() * len(lines) / 2.0 + fm.ascent()
    for i, text in enumerate(lines):
        x = rect.center().x() - fm.horizontalAdvance(text) / 2.0
        path.addText(QPointF(x, baseline + i * fm.lineSpacing()), font, text)
    shown = dict(effects)
    if line := shown.get("line"):
        shown["line"] = {**line, "width": float(line["width"]) * px_per_pt}
    last = baseline + fm.lineSpacing() * max(0, len(lines) - 1)
    paint_text_path(painter, path, shown, color, last)


__all__ = ["paint_title", "parse_title_effects", "title_effects", "title_run_xml"]
