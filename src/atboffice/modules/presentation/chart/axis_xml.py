# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``<c:title>`` of a chart axis written from the model; ``axis_titles`` draws it (#879)."""

from __future__ import annotations

import html
from typing import Any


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
    rot = ' rot="-5400000" vert="horz"' if vertical and not props.get("flat") else ""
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
