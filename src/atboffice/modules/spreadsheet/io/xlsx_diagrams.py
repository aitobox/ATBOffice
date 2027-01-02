# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""SmartArt and other graphic frames of a drawing that Ledger shows but does not edit.

A SmartArt frame names its data, layout, style and colour parts. It becomes an object of
kind ``"diagram"`` whose children are the shapes of the drawing Office stored for it, or
shapes laid out from its data. The frame's own XML is kept, so that a save which writes
the drawing part anew puts it back with the parts it belongs to.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

from atboffice.drawing.diagram_data import (
    DiagramBox,
    diagram_color,
    drawing_rel_id,
    layout_data_model,
    smartart_text_colors,
)
from atboffice.drawing.diagram_text import diagram_text_frame
from atboffice.drawing.dml import child, local_name, parse_fill
from atboffice.modules.spreadsheet.io.xlsx_drawing_shapes import (
    EMU_PER_PT,
    EMU_PER_PX,
    DrawingContext,
    _apply_fill,
    _apply_line,
    _nv_props,
    parse_shape_element,
    read_hidden,
    read_hyperlink,
)
from atboffice.modules.spreadsheet.models.floating_object import FloatingObject
from atboffice.vfs import etree as ET

logger = logging.getLogger(__name__)

_NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
_NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def frame_content(gf_el: ET.Element, name: str) -> ET.Element | None:
    """The ``name`` element (``chart``, ``relIds``) a graphic frame holds."""
    return child(child(child(gf_el, "graphic"), "graphicData"), name)


def parse_frame(
    gf_el: ET.Element, ctx: DrawingContext, part: str, width: float, height: float
) -> FloatingObject:
    """The object for a graphic frame of ``width`` x ``height`` pixels that is no chart.

    ``part`` is the drawing part the frame stands in.
    """
    obj_id, name, _ = _nv_props(gf_el, "Diagram")
    obj = FloatingObject(id=obj_id, name=name, kind="diagram", fill_type="none")
    obj.line_visible = False
    obj.hyperlink = read_hyperlink(gf_el, ctx.rels)
    obj.hidden = read_hidden(gf_el)
    rids = {
        v
        for el in gf_el.iter()
        if local_name(el.tag) != "hlinkClick"  # written from obj.hyperlink
        for k, v in el.attrib.items()
        if _is_rel_attr(k)
    }

    rel_ids = frame_content(gf_el, "relIds")
    if rel_ids is not None:
        named = {local_name(k): v for k, v in rel_ids.attrib.items()}
        try:
            data = _part(ctx, named.get("dm"))
            drawing_id = drawing_rel_id(
                data, [rid for rid, (kind, _t) in ctx.rels.items() if kind == "diagramDrawing"]
            )
            if drawing_id is not None:
                rids.add(drawing_id)
            obj.children = _diagram_shapes(ctx, named, data, drawing_id, width, height)
        except (ET.ParseError, ValueError):
            logger.warning("Could not read the diagram %r", name, exc_info=True)
    obj.frame = {
        "xml": ET.tostring(gf_el, encoding="unicode", with_tail=False),
        "part": part,
        "rids": sorted(rids & set(ctx.rels)),
    }
    return obj


def _is_rel_attr(key: Any) -> bool:
    return isinstance(key, str) and "officeDocument" in key and "relationships}" in key


def _part(ctx: DrawingContext, r_id: str | None) -> ET.Element | None:
    data = ctx.read_rel_bytes(r_id or "")
    return ET.fromstring(data) if data else None


def _diagram_shapes(
    ctx: DrawingContext,
    named: Mapping[str, str],
    data: ET.Element | None,
    drawing_id: str | None,
    width: float,
    height: float,
) -> list[FloatingObject]:
    if width <= 0 or height <= 0:
        return []
    shapes: list[FloatingObject] = []
    drawing = _part(ctx, drawing_id)
    if drawing is not None:
        colors = smartart_text_colors(data, _part(ctx, named.get("cs")), ctx.theme)
        tree = child(drawing, "spTree")
        for sp in tree.iter() if tree is not None else ():
            if local_name(sp.tag) != "sp":
                continue
            shape = _drawing_shape(sp, ctx, colors.get(sp.get("modelId", "")), width, height)
            if shape is not None:
                shapes.append(shape)
    if not shapes and data is not None:
        layout = _part(ctx, named.get("lo"))
        layout_id = layout.get("uniqueId", "") if layout is not None else ""
        colors_part = _part(ctx, named.get("cs"))
        shapes = _laid_out_shapes(data, layout_id, ctx.theme, width, height, colors_part)
    backdrop = _backdrop(data, ctx)
    if backdrop is not None:
        shapes.insert(0, backdrop)
    for place, shape in enumerate(shapes):
        shape.z_index = place
    return shapes


def _backdrop(data: ET.Element | None, ctx: DrawingContext) -> FloatingObject | None:
    """The fill (``dgm:bg``) and outline (``dgm:whole``) of the frame itself."""
    fill = parse_fill(child(data, "bg"), ctx.theme, media_resolver=None)
    out = FloatingObject(name="Background", kind="rect", geometry="rect")
    out.group_frac = (0.0, 0.0, 1.0, 1.0)
    _apply_fill(out, fill)
    _apply_line(out, child(data, "whole"), None, ctx)
    return out if out.fill_type != "none" or out.line_visible else None


def _box(xfrm: ET.Element | None) -> tuple[float, float, float, float] | None:
    """Place and size in an ``xfrm``, in EMU."""
    off, ext = child(xfrm, "off"), child(xfrm, "ext")
    if off is None or ext is None:
        return None
    return (
        float(off.get("x", "0")),
        float(off.get("y", "0")),
        float(ext.get("cx", "0")),
        float(ext.get("cy", "0")),
    )


def _drawing_shape(
    sp: ET.Element, ctx: DrawingContext, text_color: str | None, width: float, height: float
) -> FloatingObject | None:
    """A ``dsp:sp`` of the stored drawing, whose places are EMU inside the frame."""
    box = _box(child(child(sp, "spPr"), "xfrm"))
    if box is None or box[2] <= 0 or box[3] <= 0:
        return None
    font_ref = child(child(sp, "style"), "fontRef")
    if text_color and font_ref is not None:
        for old in list(font_ref):
            font_ref.remove(old)
        ET.SubElement(font_ref, f"{{{_NS_A}}}srgbClr", {"val": text_color.lstrip("#")})
    obj = parse_shape_element(sp, ctx)
    if obj is None:
        return None
    frame_w, frame_h = width * EMU_PER_PX, height * EMU_PER_PX
    obj.group_frac = (box[0] / frame_w, box[1] / frame_h, box[2] / frame_w, box[3] / frame_h)

    tx = child(sp, "txXfrm")
    text_box = _box(tx)
    if tx is not None and text_box is not None and text_box[2] > 0 and text_box[3] > 0:
        # The text rectangle may be smaller than the shape (circles, arrows).
        turn = float(tx.get("rot", "0")) / 60000.0
        direction, extra = diagram_text_frame(box, text_box, turn, obj.rotation)
        own = obj.text_insets or (0, 0, 0, 0)
        left, top, right, bottom = (
            round(have + more / EMU_PER_PX) for have, more in zip(own, extra, strict=True)
        )
        obj.text_insets = (left, top, right, bottom)
        obj.text_vert = direction or obj.text_vert
    return obj


def _style_shape(
    obj: FloatingObject, box: DiagramBox, colors: ET.Element | None, theme: Mapping[str, str]
) -> None:
    """Turn and colour a shape whose style in the diagram is known (#1273)."""
    fill = diagram_color(colors, box.style, "fill", box.index, box.count, theme)
    obj.rotation = box.rotation
    if fill is not None:
        obj.fill_color, obj.fill_alpha = fill
    own = parse_fill(box.own_look, theme)
    if own is not None and own.kind == "solid":
        obj.fill_color, obj.fill_alpha = own.color, own.alpha
    if box.is_bare:
        obj.kind, obj.fill_alpha, obj.line_visible = "text", 0.0, False
    # Pale or on nothing at all, so that its text is dark.
    on_list = box.style in ("alignAccFollowNode1", "revTx")
    text = diagram_color(colors, box.style, "txFill", box.index, box.count, theme)
    default = theme.get("dk1", "#000000") if on_list else "#FFFFFF"
    obj.text_color = text[0] if text is not None else default
    if box.bullets and box.first_bullet == 0:
        obj.text_align = "left"


def _laid_out_shapes(
    data: ET.Element,
    layout_id: str,
    theme: Mapping[str, str],
    width: float,
    height: float,
    colors: ET.Element | None = None,
) -> list[FloatingObject]:
    """Shapes for a diagram without a stored drawing, in the ``colors`` it names."""
    pt = EMU_PER_PT / EMU_PER_PX  # pixels in a point
    accent = theme.get("accent1", "#4F81BD")
    out = []
    for box in layout_data_model(data, layout_id, width / pt, height / pt):
        obj = FloatingObject(name=box.lines[0] if box.lines else "Arrow", geometry=box.geometry)
        obj.kind = "arrow" if box.is_arrow else "rect"
        obj.group_frac = (
            box.x * pt / width,
            box.y * pt / height,
            box.w * pt / width,
            box.h * pt / height,
        )
        obj.fill_color = accent
        obj.fill_alpha = 0.45 if box.is_arrow else 1.0
        obj.line_visible = not box.is_arrow
        obj.line_color = "#FFFFFF"
        obj.line_width = 1.5 * pt
        obj.text = "\n".join(
            f"• {text}" if box.bullets and i >= box.first_bullet else text
            for i, text in enumerate(box.lines)
        )
        obj.text_color = "#FFFFFF"
        obj.font_size = max(6, round(box.font_size))
        obj.text_align = "center"
        obj.text_valign = {"t": "top", "b": "bottom"}.get(box.anchor, "center")
        obj.text_bold = box.bold
        obj.text_insets = (5, 4, 5, 4)
        if box.style:
            _style_shape(obj, box, colors, theme)
        out.append(obj)
    return out


def frame_xml(obj: FloatingObject, link_rid: str | None = None) -> str:
    """The kept XML of ``obj``'s frame with the object's own name, visibility and link."""
    root = ET.fromstring((obj.frame or {})["xml"])
    c_nv = next((child(c, "cNvPr") for c in root if local_name(c.tag).startswith("nv")), None)
    if c_nv is not None:
        c_nv.set("id", str(obj.id))
        c_nv.set("name", obj.name)
        c_nv.attrib.pop("hidden", None)
        if obj.hidden:
            c_nv.set("hidden", "1")
        old = child(c_nv, "hlinkClick")
        if old is not None and (link_rid is not None or old.get(f"{{{_NS_R}}}id")):
            c_nv.remove(old)
        if link_rid is not None:
            link = ET.Element(f"{{{_NS_A}}}hlinkClick", {f"{{{_NS_R}}}id": link_rid})
            tip = (obj.hyperlink or {}).get("tooltip")
            if tip:
                link.set("tooltip", tip)
            c_nv.insert(0, link)
    return ET.tostring(root, encoding="unicode")


__all__ = ["frame_content", "frame_xml", "parse_frame"]
