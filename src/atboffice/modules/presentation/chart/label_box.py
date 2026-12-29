# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The box behind a data label (``c:spPr`` of ``c:dLbls`` or ``c:dLbl``, #1272).

A box is a plain dict with up to three parts: ``fill`` (``c``, ``a`` and, for a pattern, ``patt``
and ``bg``; or ``stops``, ``ang`` and ``path`` of a gradient), ``border`` (as
``ChartData.border``) and ``shadow`` (see ``box_shadow``). An empty one says that the label of a
point has no box where those of its series have.
"""

from __future__ import annotations

import html
from collections.abc import Mapping
from typing import Any

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QPainter, QPainterPath

from atboffice.drawing.dml import DmlFill, child, first_color, parse_fill
from atboffice.drawing.dml_painter import DASH_PATTERNS, paint_dml_fill
from atboffice.modules.presentation.chart.box_shadow import paint_shadow, read_shadow, shadow_xml
from atboffice.modules.presentation.chart.model import safe_size
from atboffice.vfs import etree as ET

#: Points between the text of a label and the edges of its box, at the sides and above and
#: below, measured on Word 2010's picture of one.
_PAD_X, _PAD_Y = 1.0, 0.5


def read_label_box(labels: ET.Element, theme: Mapping[str, str]) -> dict[str, Any] | None:
    """The box of ``c:dLbls`` or ``c:dLbl``; None when the file says nothing about one."""
    sp_pr = child(labels, "spPr")
    if sp_pr is None:
        return None
    box: dict[str, Any] = {}
    fill = parse_fill(sp_pr, theme)
    if fill is not None and fill.kind in ("solid", "pattern", "gradient"):
        spec: dict[str, Any] = {"c": fill.color}
        if fill.alpha < 1.0:
            spec["a"] = fill.alpha
        if fill.kind == "pattern":
            spec |= {"patt": fill.pattern, "bg": fill.bg_color}
        elif fill.kind == "gradient":
            spec |= {
                "stops": [list(stop) for stop in fill.stops],
                "ang": fill.angle,
                "path": fill.grad_type,
            }
        box["fill"] = spec
    line = child(sp_pr, "ln")
    color = first_color(child(line, "solidFill"), theme)
    if line is not None and color is not None:
        width = safe_size(line.get("w", "9525"))
        box["border"] = {"c": color[0], "w": width / 12700.0 if width else 0.75}
        if color[1] < 1.0:
            box["border"]["a"] = color[1]
        dash = child(line, "prstDash")
        if dash is not None and DASH_PATTERNS.get(dash.get("val", "")):
            box["border"]["dash"] = dash.get("val")
    if box and (shadow := read_shadow(labels, theme)):
        box["shadow"] = shadow
    return box


def _color_xml(color: Any, alpha: Any = None) -> str:
    share = 1.0 if alpha is None else float(alpha)
    inner = f'<a:alpha val="{round(share * 100000)}"/>' if share < 1.0 else ""
    text = html.escape(str(color).lstrip("#")[:6].upper())
    return f'<a:srgbClr val="{text}">{inner}</a:srgbClr>'


def label_box_xml(box: Mapping[str, Any] | None) -> str:
    """``c:spPr`` of a label's box; empty for None."""
    if box is None:
        return ""
    fill, border = box.get("fill"), box.get("border")
    if not fill:
        fill_xml = "<a:noFill/>"
    elif fill.get("patt"):
        fill_xml = (
            f'<a:pattFill prst="{html.escape(str(fill["patt"]))}">'
            f"<a:fgClr>{_color_xml(fill['c'], fill.get('a'))}</a:fgClr>"
            f"<a:bgClr>{_color_xml(fill['bg'])}</a:bgClr></a:pattFill>"
        )
    elif fill.get("stops"):
        stops = "".join(
            f'<a:gs pos="{round(float(at) * 100000)}">{_color_xml(color, alpha)}</a:gs>'
            for at, color, alpha in fill["stops"]
        )
        path = str(fill.get("path") or "lin")
        turn = round(float(fill.get("ang", 90.0)) % 360 * 60000)
        way = f'<a:path path="{path}"/>' if path != "lin" else f'<a:lin ang="{turn}" scaled="0"/>'
        fill_xml = f"<a:gradFill><a:gsLst>{stops}</a:gsLst>{way}</a:gradFill>"
    else:
        fill_xml = f"<a:solidFill>{_color_xml(fill['c'], fill.get('a'))}</a:solidFill>"
    if border:
        dash = f'<a:prstDash val="{border["dash"]}"/>' if border.get("dash") else ""
        line = (
            f'<a:ln w="{round(float(border.get("w") or 0.75) * 12700)}"><a:solidFill>'
            f"{_color_xml(border['c'], border.get('a'))}</a:solidFill>{dash}</a:ln>"
        )
    else:
        line = "<a:ln><a:noFill/></a:ln>"
    return f"<c:spPr>{fill_xml}{line}{shadow_xml(box.get('shadow'))}</c:spPr>"


def _dml_fill(fill: Mapping[str, Any]) -> DmlFill:
    base = DmlFill(color=str(fill["c"]), alpha=float(fill.get("a", 1.0)))
    if fill.get("patt"):
        base.kind, base.pattern, base.bg_color = "pattern", str(fill["patt"]), str(fill["bg"])
    elif fill.get("stops"):
        base.kind = "gradient"
        base.stops = [(float(at), str(color), float(a)) for at, color, a in fill["stops"]]
        base.angle = float(fill.get("ang", 90.0))
        base.grad_type = str(fill.get("path") or "lin")
    return base


def paint_label_box(
    painter: QPainter, box: Mapping[str, Any], text: QRectF, px_per_pt: float
) -> None:
    """Paint ``box`` round the rectangle ``text`` a label takes up."""
    from atboffice.modules.presentation.chart.renderers.common import border_pen

    rect = text.adjusted(*(v * px_per_pt for v in (-_PAD_X, -_PAD_Y, _PAD_X, _PAD_Y)))
    fill, border, shadow = box.get("fill"), box.get("border"), box.get("shadow")
    painter.save()
    if fill:
        if shadow:
            paint_shadow(painter, shadow, rect, px_per_pt)
        path = QPainterPath()
        path.addRect(rect)
        paint_dml_fill(painter, path, rect, _dml_fill(fill))
    if border:
        painter.setPen(border_pen(border, join="miter"))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(rect)
    painter.restore()


__all__ = ["label_box_xml", "paint_label_box", "read_label_box"]
