# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``<xdr:txBody>`` of a shape written from the model (the reading side is
``xlsx_drawing_shapes``)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from xml.sax.saxutils import escape, quoteattr

from atboffice.modules.spreadsheet.models.shape_text import RUN_FIELDS, text_lines

_ALGN = {"center": "ctr", "right": "r"}
_ANCHOR = {"center": "ctr", "bottom": "b"}
_EMU_PER_PX = 9525
_NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
_NS_A14 = "http://schemas.microsoft.com/office/drawing/2010/main"
_NS_MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"


def _hex(color: Any) -> str:
    return (str(color or "").lstrip("#").upper() or "000000")[:6]


def _alpha(value: Any) -> str:
    alpha = 1.0 if value is None else float(value)
    return f'<a:alpha val="{round(max(0.0, alpha) * 100000)}"/>' if alpha < 1.0 else ""


def _outline_xml(line: dict[str, Any] | None) -> str:
    if not line:
        return ""
    width = round(float(line.get("width") or 0.0) * _EMU_PER_PX)
    return (
        f'<a:ln w="{width}"><a:solidFill><a:srgbClr val="{_hex(line.get("color"))}">'
        f"{_alpha(line.get('alpha'))}</a:srgbClr></a:solidFill></a:ln>"
    )


def _fill_xml(fill: Any, color: str) -> str:
    """The text's own gradient, else its colour; pictures and patterns become the colour."""
    if fill is not None and fill.kind == "gradient" and len(fill.stops) >= 2:
        stops = "".join(
            f'<a:gs pos="{round(pos * 100000)}"><a:srgbClr val="{_hex(c)}">{_alpha(a)}'
            "</a:srgbClr></a:gs>"
            for pos, c, a in fill.stops
        )
        if fill.grad_type == "lin":
            path = f'<a:lin ang="{round(fill.angle % 360 * 60000)}" scaled="0"/>'
        else:
            sides = zip("ltrb", fill.fill_to_rect or (0.5, 0.5, 0.5, 0.5), strict=True)
            rect = " ".join(f'{side}="{round(v * 100000)}"' for side, v in sides)
            path = f'<a:path path="{fill.grad_type}"><a:fillToRect {rect}/></a:path>'
        return f"<a:gradFill><a:gsLst>{stops}</a:gsLst>{path}</a:gradFill>"
    return f'<a:solidFill><a:srgbClr val="{color}"/></a:solidFill>'


def _equation_xml(run: dict[str, Any], text_run: str) -> str:
    """An equation as Excel writes it: ``text_run`` is for programs that cannot show it."""
    from atboffice.modules.writer.models.omml import parse_omml, serialize_omml
    from atboffice.vfs import etree as ET

    root = serialize_omml(parse_omml(run["math"]))
    if run.get("restyled"):
        size, color = str(round(float(run["size"]) * 100)), _hex(run["color"])
        for r_pr in root.iter(f"{{{_NS_A}}}rPr"):
            r_pr.set("sz", size)
            for old in r_pr.findall(f"{{{_NS_A}}}solidFill"):
                r_pr.remove(old)
            fill = ET.Element(f"{{{_NS_A}}}solidFill")
            ET.SubElement(fill, f"{{{_NS_A}}}srgbClr").set("val", color)
            outline = r_pr.find(f"{{{_NS_A}}}ln")
            r_pr.insert(0 if outline is None else list(r_pr).index(outline) + 1, fill)
    return (
        f'<mc:AlternateContent xmlns:mc="{_NS_MC}"><mc:Choice xmlns:a14="{_NS_A14}"'
        f' Requires="a14"><a14:m>{ET.tostring(root, encoding="unicode")}</a14:m></mc:Choice>'
        f"<mc:Fallback>{text_run}</mc:Fallback></mc:AlternateContent>"
    )


def _run_xml(run: dict[str, Any], effect_list: Callable[[dict[str, Any]], str]) -> str:
    effects = run.get("effects") or {}
    face = quoteattr(str(run["family"]))
    flags = "".join(
        f' {attr}="1"' for attr, key in (("b", "bold"), ("i", "italic")) if run.get(key)
    )
    if run.get("underline"):
        flags += f" u={quoteattr(str(run['underline']))}"
    if run.get("spacing"):
        flags += f' spc="{round(float(run["spacing"]) * 100)}"'
    line_fill = ""
    if run.get("underline") and run.get("underline_color"):
        own = _hex(run["underline_color"])
        line_fill = f'<a:uFill><a:solidFill><a:srgbClr val="{own}"/></a:solidFill></a:uFill>'
    text_run = (
        f'<a:r><a:rPr lang="en-US" sz="{round(float(run["size"]) * 100)}"{flags}>'
        f"{_outline_xml(effects.get('line'))}{_fill_xml(effects.get('fill'), _hex(run['color']))}"
        f"{effect_list(effects)}{line_fill}"
        f"<a:latin typeface={face}/><a:ea typeface={face}/></a:rPr>"
        f"<a:t>{escape(run['text'])}</a:t></a:r>"
    )
    return _equation_xml(run, text_run) if run.get("math") else text_run


def _body_pr_xml(obj: Any) -> str:
    attrs = ['vertOverflow="clip"', 'horzOverflow="clip"']
    if not obj.text_wrap:
        attrs.append('wrap="none"')
    if obj.text_vert and obj.text_vert != "horz":
        attrs.append(f"vert={quoteattr(obj.text_vert)}")
    if obj.text_insets is not None:
        names = ("lIns", "tIns", "rIns", "bIns")
        attrs += [
            f'{name}="{round(px * _EMU_PER_PX)}"'
            for name, px in zip(names, obj.text_insets, strict=True)
        ]
    if obj.text_valign in _ANCHOR:
        attrs.append(f'anchor="{_ANCHOR[obj.text_valign]}"')
    if obj.text_upright:
        attrs.append('upright="1"')
    return f"<a:bodyPr {' '.join(attrs)}/>"


def shape_text_body_xml(
    obj: Any, effect_list: Callable[[dict[str, Any]], str] = lambda _effects: ""
) -> str:
    """The text of ``obj``: one paragraph per line, one run per format.

    ``effect_list`` makes the ``a:effectLst`` of a run's WordArt styling.
    """
    lines = text_lines(obj)
    if lines is None:
        whole = {key: getattr(obj, name) for key, name in RUN_FIELDS.items()}
        whole["effects"] = obj.text_effects
        lines = [
            {"align": obj.text_align, "runs": [{"text": text, **whole}]}
            for text in (obj.text or "").split("\n")
        ]
    paragraphs = []
    for line in lines:
        algn = _ALGN.get(line["align"])
        runs = "".join(_run_xml(run, effect_list) for run in line["runs"])
        p_pr = f'<a:pPr algn="{algn}"/>' if algn else ""
        paragraphs.append(f"<a:p>{p_pr}{runs}</a:p>")
    return f"<xdr:txBody>{_body_pr_xml(obj)}<a:lstStyle/>{''.join(paragraphs)}</xdr:txBody>"
