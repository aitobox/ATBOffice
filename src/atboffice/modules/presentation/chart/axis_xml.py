# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``<c:title>`` of a chart axis written from the model; ``axis_titles`` draws it (#879)."""

from __future__ import annotations

import html
from typing import Any

from atboffice.modules.presentation.chart.value_format import value_format_xml

#: Text directions that stack upright letters, in columns from left to right or right to left.
STACKED = ("wordArtVert", "wordArtVertRtl")


def axis_bounds_xml(axis: dict[str, Any] | None) -> str:
    """``c:max`` and ``c:min`` of an axis that does not scale itself (inside ``c:scaling``)."""
    axis = axis or {}
    return "".join(
        f'<c:{tag} val="{float(axis[tag]):.15g}"/>'
        for tag in ("max", "min")
        if axis.get(tag) is not None
    )


def x_axis_xml(
    axis: dict[str, Any] | None, ax_id: int, cross_id: int, *, grid: bool = False
) -> str:
    """The horizontal axis of a scatter or bubble chart: a value axis, not categories (#912)."""
    axis = axis or {}
    orientation = "maxMin" if axis.get("rev") else "minMax"
    major = f'<c:majorUnit val="{float(axis["major"]):.15g}"/>' if axis.get("major") else ""
    return (
        f'<c:valAx><c:axId val="{ax_id}"/><c:scaling><c:orientation val="{orientation}"/>'
        f'{axis_bounds_xml(axis)}</c:scaling><c:delete val="{int(bool(axis.get("delete")))}"/>'
        f'<c:axPos val="b"/>{"<c:majorGridlines/>" if grid else ""}'
        f"{axis_title_xml(axis, vertical=False)}"
        f"{value_format_xml(axis)}"
        f'<c:majorTickMark val="{html.escape(str(axis.get("tick") or "out"))}"/>'
        '<c:minorTickMark val="none"/><c:tickLblPos val="nextTo"/>'
        f'<c:crossAx val="{cross_id}"/><c:crosses val="autoZero"/>'
        f'<c:crossBetween val="midCat"/>{major}</c:valAx>'
    )


def axis_title_xml(axis: dict[str, Any] | None, *, vertical: bool) -> str:
    """``<c:title>`` of an axis, or nothing when it has none."""
    axis = axis or {}
    text = str(axis.get("title") or "")
    if not text:
        return ""
    props = axis.get("titleTx") or {}
    size = f' sz="{round(float(props["sz"]) * 100)}"' if props.get("sz") else ""
    bold = int(bool(props.get("b", True)))
    color = str(props.get("color") or "").lstrip("#")
    fill = f'<a:solidFill><a:srgbClr val="{color[:6]}"/></a:solidFill>' if color else ""
    if props.get("vert") in STACKED:
        rot = f' rot="0" vert="{props["vert"]}"'
    elif vertical:  # stated also when it is not turned: Office turns it otherwise
        rot = f' rot="{0 if props.get("flat") else -5400000}" vert="horz"'
    else:
        rot = ""
    paragraphs = "".join(
        f'<a:p><a:pPr><a:defRPr{size} b="{bold}">{fill}</a:defRPr></a:pPr>'
        f'<a:r><a:rPr lang="en-US"{size} b="{bold}">{fill}</a:rPr>'
        f"<a:t>{html.escape(line)}</a:t></a:r></a:p>"
        for line in text.split("\n")
    )
    return (
        f"<c:title><c:tx><c:rich><a:bodyPr{rot}/><a:lstStyle/>{paragraphs}</c:rich></c:tx>"
        '<c:overlay val="0"/></c:title>'
    )
