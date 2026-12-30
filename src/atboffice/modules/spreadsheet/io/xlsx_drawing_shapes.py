# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""SpreadsheetML drawing content parsing: pictures, shapes, connectors and groups.

Turns the content element of an ``xdr:*Anchor`` (``xdr:pic``, ``xdr:sp``,
``xdr:cxnSp``, ``xdr:grpSp``) into a :class:`FloatingObject`. Anchor geometry is
handled by the caller in ``xlsx_reader``.
"""

from __future__ import annotations

import zipfile
from collections.abc import Container, Mapping
from dataclasses import dataclass, field
from typing import Any

from atboffice.drawing.dml import (
    DmlFill,
    _pct,
    child,
    children,
    first_color,
    local_name,
    parse_fill,
)
from atboffice.drawing.shape_style import (
    parse_effect_lst,
    parse_shape_geometry,
    resolve_shape_fill,
    resolve_shape_line,
)
from atboffice.drawing.text_effects_xml import parse_reflection
from atboffice.modules.spreadsheet.models.floating_object import FloatingObject
from atboffice.modules.spreadsheet.models.shape_text import make_text_runs
from atboffice.vfs import etree as ET
from atboffice.vfs.strict_ooxml import part_to_transitional

EMU_PER_PX = 9525
EMU_PER_PT = 12700

SHAPE_TAGS = ("pic", "sp", "cxnSp", "grpSp", "graphicFrame")


@dataclass
class DrawingContext:
    """Shared state while parsing one drawing part."""

    zip_file: zipfile.ZipFile
    rels: Mapping[str, tuple[str, str]]
    theme: Mapping[str, str]
    theme_fmt: Mapping[str, list[ET.Element]] | None = None

    def read_rel_bytes(self, r_id: str) -> bytes | None:
        if not r_id or r_id not in self.rels:
            return None
        target = self.rels[r_id][1]
        if target in self.zip_file.namelist():
            return self.zip_file.read(target)
        return None


@dataclass
class Xfrm:
    """An ``a:xfrm`` in EMU (``ch_*`` only for group transforms)."""

    x: int = 0
    y: int = 0
    cx: int = 0
    cy: int = 0
    ch_x: int = 0
    ch_y: int = 0
    ch_cx: int = 0
    ch_cy: int = 0
    flip_h: bool = False
    flip_v: bool = False
    rot: int = 0  # 60000ths of a degree


def _int_attr(el: ET.Element | None, name: str) -> int:
    if el is None:
        return 0
    try:
        return int(el.get(name, "0"))
    except ValueError:
        return 0


def _bool_attr(el: ET.Element | None, name: str) -> bool:
    return el is not None and el.get(name, "0") in ("1", "true")


def _slicer_choice_frame(branch: ET.Element) -> ET.Element | None:
    """The graphic frame of an ``mc:Choice`` branch that holds an Excel 2010 slicer."""
    from atboffice.modules.spreadsheet.io.xlsx_slicers import slicer_name

    for g in branch:
        if local_name(g.tag) == "graphicFrame" and slicer_name(g) is not None:
            return g
    return None


def first_shape_element(anchor_el: ET.Element) -> ET.Element | None:
    """Return the drawing content of an anchor, unwrapping ``mc:AlternateContent``.

    Excel 2010 draws its own slicers, so their graphic frame is returned. Timelines and
    table slicers came later; Excel 2010 shows their fallback shape, and so do we.
    """
    for c in anchor_el:
        name = local_name(c.tag)
        if name in SHAPE_TAGS:
            return c
        if name == "AlternateContent":
            choices = [b for b in c if local_name(b.tag) == "Choice"]
            for choice in choices:
                frame = _slicer_choice_frame(choice)
                if frame is not None:
                    return frame
            # Prefer the Fallback branch: it uses only core DrawingML.
            branches = [b for b in c if local_name(b.tag) == "Fallback"]
            branches += choices
            for branch in branches:
                for g in branch:
                    if local_name(g.tag) in SHAPE_TAGS and not _is_slicer_frame(g):
                        return g
    return None


def _is_slicer_frame(el: ET.Element) -> bool:
    """A slicer or timeline graphic frame, which only its own Office version can draw."""
    if local_name(el.tag) != "graphicFrame":
        return False
    gdata = child(child(el, "graphic"), "graphicData")
    return gdata is not None and "slicer" in (gdata.get("uri") or "").lower()


def element_xfrm(el: ET.Element) -> Xfrm | None:
    """Return the transform from an element's ``spPr``/``grpSpPr``."""
    props = child(el, "grpSpPr") if local_name(el.tag) == "grpSp" else child(el, "spPr")
    if props is None and local_name(el.tag) == "graphicFrame":
        props = el  # xdr:graphicFrame carries xdr:xfrm directly
    xfrm = child(props, "xfrm")
    if xfrm is None:
        return None
    off, ext = child(xfrm, "off"), child(xfrm, "ext")
    ch_off, ch_ext = child(xfrm, "chOff"), child(xfrm, "chExt")
    return Xfrm(
        x=_int_attr(off, "x"),
        y=_int_attr(off, "y"),
        cx=_int_attr(ext, "cx"),
        cy=_int_attr(ext, "cy"),
        ch_x=_int_attr(ch_off, "x"),
        ch_y=_int_attr(ch_off, "y"),
        ch_cx=_int_attr(ch_ext, "cx"),
        ch_cy=_int_attr(ch_ext, "cy"),
        flip_h=_bool_attr(xfrm, "flipH"),
        flip_v=_bool_attr(xfrm, "flipV"),
        rot=_int_attr(xfrm, "rot"),
    )


def _nv_props(el: ET.Element, default_name: str) -> tuple[int, str, ET.Element | None]:
    """Return (id, name, cNv*Pr element) from the element's non-visual properties."""
    for c in el:
        if local_name(c.tag).startswith("nv"):
            c_nv = child(c, "cNvPr")
            obj_id = _int_attr(c_nv, "id") or 1
            name = (c_nv.get("name") if c_nv is not None else None) or default_name
            specific = next(
                (g for g in c if local_name(g.tag).startswith("cNv") and g is not c_nv), None
            )
            return obj_id, name, specific
    return 1, default_name, None


def read_hidden(el: ET.Element) -> bool:
    """Whether the object was hidden in the Selection pane (``cNvPr@hidden``)."""
    c_nv = next((child(c, "cNvPr") for c in el if local_name(c.tag).startswith("nv")), None)
    return _bool_attr(c_nv, "hidden")


def read_hyperlink(el: ET.Element, rels: Mapping[str, tuple[str, str]]) -> dict[str, str] | None:
    """The click hyperlink in an object's ``cNvPr``: target, place in the file and tooltip."""
    c_nv = next((child(c, "cNvPr") for c in el if local_name(c.tag).startswith("nv")), None)
    link = child(c_nv, "hlinkClick")
    if link is None:
        return None
    r_id = next((v for k, v in link.attrib.items() if local_name(k) == "id"), "")
    target = rels[r_id][1] if r_id in rels else ""
    if not target:
        return None  # an action such as a macro, which has no address
    location = ""
    if target.startswith("#"):
        target, location = "", target[1:]
    return {"target": target, "location": location, "tooltip": link.get("tooltip") or ""}


def _apply_fill(obj: FloatingObject, fill: DmlFill | None) -> None:
    if fill is None or fill.kind == "none":
        obj.fill_type = "none"
        return
    obj.fill_type = fill.kind
    obj.fill_color = fill.color
    obj.fill_alpha = fill.alpha
    if fill.kind == "gradient":
        obj.gradient_stops = list(fill.stops)
        obj.gradient_angle = fill.angle
        obj.gradient_type = fill.grad_type or "lin"
        obj.gradient_fill_to_rect = fill.fill_to_rect
    elif fill.kind == "pattern":
        obj.pattern = fill.pattern
        obj.pattern_bg = fill.bg_color
        obj.pattern_bg_alpha = fill.bg_alpha
    elif fill.kind == "blip":
        obj.image_data = fill.image_bytes
        obj.blip_tile = fill.blip_tile


def parse_shape_element(
    el: ET.Element, ctx: DrawingContext, group_fill: DmlFill | None = None
) -> FloatingObject | None:
    """Parse ``xdr:pic``/``xdr:sp``/``xdr:cxnSp``/``xdr:grpSp`` into a FloatingObject."""
    tag = local_name(el.tag)
    obj: FloatingObject | None = None
    if tag == "pic":
        obj = _parse_pic(el, ctx)
    elif tag in ("sp", "cxnSp"):
        obj = _parse_sp(el, ctx, group_fill, connector=(tag == "cxnSp"))
    elif tag == "grpSp":
        obj = _parse_group(el, ctx, group_fill)
    if obj is not None:
        obj.hyperlink = read_hyperlink(el, ctx.rels)
        obj.hidden = read_hidden(el)
    return obj


def _parse_group(el: ET.Element, ctx: DrawingContext, group_fill: DmlFill | None) -> FloatingObject:
    obj_id, name, _ = _nv_props(el, "Group")
    grp_pr = child(el, "grpSpPr")
    own_fill = (
        parse_fill(grp_pr, ctx.theme, group_fill, media_resolver=ctx.read_rel_bytes) or group_fill
    )
    xf = element_xfrm(el) or Xfrm()
    ch_x, ch_y = (xf.ch_x, xf.ch_y) if xf.ch_cx and xf.ch_cy else (xf.x, xf.y)
    ch_cx, ch_cy = (xf.ch_cx, xf.ch_cy) if xf.ch_cx and xf.ch_cy else (xf.cx, xf.cy)

    group = FloatingObject(id=obj_id, name=name, kind="group", fill_type="none")
    group.line_visible = False
    for c in el:
        if local_name(c.tag) not in ("pic", "sp", "cxnSp", "grpSp"):
            continue
        sub = parse_shape_element(c, ctx, own_fill)
        if sub is None:
            continue
        cxf = element_xfrm(c)
        if cxf is not None and ch_cx > 0 and ch_cy > 0:
            sub.group_frac = (
                (cxf.x - ch_x) / ch_cx,
                (cxf.y - ch_y) / ch_cy,
                cxf.cx / ch_cx,
                cxf.cy / ch_cy,
            )
        else:
            sub.group_frac = (0.0, 0.0, 1.0, 1.0)
        sub.z_index = len(group.children)
        group.children.append(sub)
    # A group's own effects (5c3c92b71c63c: a glow round each button) wrap its content.
    eff = parse_effect_lst(grp_pr, ctx.theme, theme_fmt=ctx.theme_fmt)
    if eff is not None:
        if eff.outer_shadow is not None:
            group.shadow = dict(eff.outer_shadow)
        if eff.glow is not None:
            group.glow = dict(eff.glow)
    return group


def _picture_mime(part: str, data: bytes) -> str:
    """Content type of a picture part; metafiles are known by their bytes, as in Excel."""
    from atboffice.vfs.metafile import is_emf, is_wmf

    if is_emf(data):
        return "image/x-emf"
    if is_wmf(data):
        return "image/x-wmf"
    if part.lower().endswith((".jpg", ".jpeg")):
        return "image/jpeg"
    return "image/png"


def _source_crop(blip_fill: ET.Element | None) -> tuple[float, float, float, float] | None:
    """The fractions ``a:srcRect`` cuts from the sides of a picture, or None without any."""
    rect = child(blip_fill, "srcRect")
    if rect is None:
        return None
    left, top, right, bottom = (_pct(rect, side) for side in ("l", "t", "r", "b"))
    if not any((left, top, right, bottom)) or left + right >= 1.0 or top + bottom >= 1.0:
        return None  # nothing is cut, or nothing would be left
    return left, top, right, bottom


def _parse_pic(el: ET.Element, ctx: DrawingContext) -> FloatingObject:
    obj_id, name, c_nv_pic = _nv_props(el, "Picture")
    pic_locks = child(c_nv_pic, "picLocks")

    img_bytes: bytes | None = None
    img_mime = "image/png"
    blip = child(child(el, "blipFill"), "blip")
    if blip is not None:
        embed_id = next((v for k, v in blip.attrib.items() if local_name(k) == "embed"), None)
        if embed_id and embed_id in ctx.rels:
            target = ctx.rels[embed_id][1]
            if target in ctx.zip_file.namelist():
                img_bytes = ctx.zip_file.read(target)
                img_mime = _picture_mime(target, img_bytes)

    obj = FloatingObject(
        id=obj_id,
        name=name,
        kind="image",
        image_data=img_bytes,
        image_mime=img_mime,
        fill_type="none",
        lock_aspect=_bool_attr(pic_locks, "noChangeAspect"),
    )
    if crop := _source_crop(child(el, "blipFill")):
        obj.image_adjust["crop"] = crop
    _apply_line(obj, child(el, "spPr"), None, ctx)
    eff = parse_effect_lst(child(el, "spPr"), ctx.theme, theme_fmt=ctx.theme_fmt)
    if eff is not None:
        obj.shadow = dict(eff.outer_shadow) if eff.outer_shadow is not None else None
        obj.glow = dict(eff.glow) if eff.glow is not None else None
    xf = element_xfrm(el)
    if xf is not None:
        obj.flip_h, obj.flip_v = xf.flip_h, xf.flip_v
        obj.rotation = xf.rot / 60000.0
        if xf.rot and (xf.cx > 0 or xf.cy > 0):
            obj.xfrm_size = (xf.cx / EMU_PER_PX, xf.cy / EMU_PER_PX)
    return obj


def _style_ref(style: ET.Element | None, name: str) -> tuple[int, ET.Element | None]:
    ref = child(style, name)
    if ref is None:
        return -1, None
    try:
        return int(ref.get("idx", "0")), ref
    except ValueError:
        return 0, ref


def _apply_line(
    obj: FloatingObject,
    sp_pr: ET.Element | None,
    style: ET.Element | None,
    ctx: DrawingContext,
) -> None:
    """Resolve outline from ``a:ln`` with ``lnRef`` style fallback; default is no line."""
    line = resolve_shape_line(sp_pr, style, ctx.theme, theme_fmt=ctx.theme_fmt)
    obj.line_visible = line.visible
    obj.line_color = line.color if line.visible else obj.line_color
    obj.line_alpha = line.alpha
    obj.line_width = max(0.5, line.width)
    obj.line_dash = line.dash
    obj.line_custom_dash = list(line.custom_dash) if line.custom_dash else None
    obj.line_cap = line.cap
    obj.line_join = line.join
    obj.line_cmpd = line.cmpd
    if line.head:
        obj.head_end = line.head.get("type", "")
        obj.head_end_spec = dict(line.head)
    if line.tail:
        obj.tail_end = line.tail.get("type", "")
        obj.tail_end_spec = dict(line.tail)


_ALGN_MAP = {
    "l": "left",
    "ctr": "center",
    "r": "right",
    "just": "left",
    "dist": "center",
}

_ANCHOR_V_MAP = {
    "t": "top",
    "ctr": "center",
    "b": "bottom",
}


def _pick_typeface(r_pr: ET.Element | None) -> str | None:
    if r_pr is None:
        return None
    for tag in ("latin", "ea", "cs"):
        el = child(r_pr, tag)
        face = el.get("typeface") if el is not None else None
        if face and not face.startswith("+"):
            return face
    return None


@dataclass
class _ParsedTextStyle:
    text: str
    font_size: int
    font_family: str
    text_color: str
    bold: bool = False
    italic: bool = False
    align: str = "left"
    valign: str = "top"
    upright: bool = False
    vert: str = "horz"
    insets: tuple[int, int, int, int] | None = None
    wrap: bool = True
    effects: dict[str, Any] | None = None
    lines: list[dict[str, Any]] = field(default_factory=list)


def _text_effects(r_pr: ET.Element | None, ctx: DrawingContext) -> dict[str, Any] | None:
    """WordArt text styling of a run (#772): a gradient or picture fill, an outline,
    and an outer shadow or glow. None when the run is plain solid-colour text."""
    if r_pr is None:
        return None
    out: dict[str, Any] = {}
    fill = parse_fill(r_pr, ctx.theme, None, media_resolver=ctx.read_rel_bytes)
    if fill is not None and fill.kind in ("gradient", "blip", "pattern"):
        out["fill"] = fill
    ln = child(r_pr, "ln")
    if ln is not None and child(ln, "noFill") is None:
        res = first_color(child(ln, "solidFill"), ctx.theme)
        if res is not None:
            width = _int_attr(ln, "w") or 0
            out["line"] = {
                "color": res[0],
                "alpha": res[1],
                "width": width / EMU_PER_PX,  # 0: a hairline
            }
    eff = parse_effect_lst(r_pr, ctx.theme, theme_fmt=ctx.theme_fmt)
    if eff is not None:
        if eff.outer_shadow is not None:
            out["shadow"] = dict(eff.outer_shadow)
        if eff.glow is not None:
            out["glow"] = dict(eff.glow)
    if reflection := parse_reflection(child(r_pr, "effectLst")):
        out["reflection"] = reflection
    return out or None


def _run_style(
    r_pr: ET.Element | None, base: dict[str, Any], ctx: DrawingContext
) -> dict[str, Any]:
    """The format of a run: ``base`` with what its ``rPr`` states."""
    out = dict(base)
    if r_pr is None:
        return out
    size = _int_attr(r_pr, "sz")
    if size:
        out["size"] = max(1.0, size / 100.0)
    out["family"] = _pick_typeface(r_pr) or out["family"]
    if "b" in r_pr.attrib:
        out["bold"] = _bool_attr(r_pr, "b")
    if "i" in r_pr.attrib:
        out["italic"] = _bool_attr(r_pr, "i")
    color = first_color(child(r_pr, "solidFill"), ctx.theme)
    if color is not None:
        out["color"] = color[0]
    effects = _text_effects(r_pr, ctx)
    if effects is not None:
        out["effects"] = effects
    _read_underline(r_pr, out, ctx)
    if "spc" in r_pr.attrib:  # hundredths of a point (#1289)
        out.pop("spacing", None)
        if spacing := _int_attr(r_pr, "spc"):
            out["spacing"] = spacing / 100.0
    return out


def _read_underline(r_pr: ET.Element, out: dict[str, Any], ctx: DrawingContext) -> None:
    """The underline of a run and its own colour (#1288); ``uFillTx`` is that of the text."""
    if "u" in r_pr.attrib:
        out.pop("underline", None)
        if r_pr.get("u") != "none":
            out["underline"] = r_pr.get("u")
    fill = child(r_pr, "uFill")
    own = child(fill if fill is not None else child(r_pr, "uLn"), "solidFill")
    color = first_color(own, ctx.theme)
    if color is not None:
        out["underline_color"] = color[0]
    elif child(r_pr, "uFillTx") is not None:
        out.pop("underline_color", None)
    if "underline" not in out:
        out.pop("underline_color", None)


def _equation_run(
    zone: ET.Element, base: dict[str, Any], ctx: DrawingContext
) -> dict[str, Any] | None:
    """The run of an ``<m:oMathPara>`` or ``<m:oMath>``; None when nothing is in it."""
    from atboffice.modules.writer.models.math_linear import nodes_to_linear
    from atboffice.modules.writer.models.omml import parse_omml

    item = parse_omml(zone)
    text = (nodes_to_linear(item.nodes) or item.plain_text()).replace("\n", " ")
    if not text or not item.raw_xml:
        return None
    # Its look comes from the first DrawingML properties inside the equation.
    props = (el for el in zone.iter(ET.Element) if local_name(el.tag) == "rPr")
    r_pr = next((el for el in props if "drawingml" in el.tag), None)
    style = _run_style(r_pr, {**base, "family": "Cambria Math"}, ctx)
    style.pop("effects", None)
    # Kept in Transitional names; saving a Strict workbook translates the whole part.
    xml = part_to_transitional(item.raw_xml.encode("utf-8")).decode("utf-8")
    return {"text": text, **style, "math": xml}


def _paragraph_items(p_el: ET.Element) -> list[ET.Element]:
    """The children of a paragraph, with Office Math zones out of their wrappers.

    Excel writes ``<a14:m>`` in the ``mc:Choice`` of an ``mc:AlternateContent``; the text in
    its ``mc:Fallback`` stands for an equation that cannot be read.
    """
    out: list[ET.Element] = []
    for el in p_el:
        name = local_name(el.tag)
        if name == "m":
            out += [z for z in el if local_name(z.tag) in ("oMathPara", "oMath")]
        elif name == "AlternateContent":
            choices = [i for c in children(el, "Choice") for i in _paragraph_items(c)]
            fallback = child(el, "Fallback")
            out += choices or (_paragraph_items(fallback) if fallback is not None else [])
        else:
            out.append(el)
    return out


def _parse_text(sp_el: ET.Element, ctx: DrawingContext, default_color: str) -> _ParsedTextStyle:
    lines: list[str] = []
    font_sz, font_fam, txt_col = 11, "Calibri", default_color
    bold = False
    italic = False
    align = "left"
    align_set = False
    valign = "top"
    upright = False
    vert = "horz"
    insets: tuple[int, int, int, int] | None = None
    wrap = True
    effects: dict[str, Any] | None = None
    styled: list[dict[str, Any]] = []

    tx_body = child(sp_el, "txBody")
    if tx_body is not None:
        body_pr = child(tx_body, "bodyPr")
        if body_pr is not None:
            valign = _ANCHOR_V_MAP.get(body_pr.get("anchor", "t"), "top")
            upright = _bool_attr(body_pr, "upright")
            vert = body_pr.get("vert", "horz") or "horz"
            wrap = body_pr.get("wrap") != "none"
            if any(k in body_pr.attrib for k in ("lIns", "tIns", "rIns", "bIns")):
                # Default DrawingML margins: 91440 EMU (9.6px) L/R, 45720 EMU (4.8px) T/B
                def _ins(attr: str, default_emu: int) -> int:
                    raw = body_pr.get(attr)
                    if raw is None:
                        return round(default_emu / EMU_PER_PX)
                    try:
                        return max(0, round(int(raw) / EMU_PER_PX))
                    except ValueError:
                        return round(default_emu / EMU_PER_PX)

                insets = (
                    _ins("lIns", 91440),
                    _ins("tIns", 45720),
                    _ins("rIns", 91440),
                    _ins("bIns", 45720),
                )

    for p_el in tx_body if tx_body is not None else []:
        if local_name(p_el.tag) != "p":
            continue
        p_pr = child(p_el, "pPr")
        if p_pr is not None and not align_set:
            algn = p_pr.get("algn")
            if algn in _ALGN_MAP:
                align = _ALGN_MAP[algn]
                align_set = True
        def_r_pr = child(p_pr, "defRPr") if p_pr is not None else None
        if def_r_pr is not None:
            sz = _int_attr(def_r_pr, "sz")
            if sz:
                font_sz = max(6, sz // 100)
            face = _pick_typeface(def_r_pr)
            if face:
                font_fam = face
            if "b" in def_r_pr.attrib:
                bold = _bool_attr(def_r_pr, "b")
            if "i" in def_r_pr.attrib:
                italic = _bool_attr(def_r_pr, "i")
            res = first_color(child(def_r_pr, "solidFill"), ctx.theme)
            if res is not None:
                txt_col = res[0]
            effects = _text_effects(def_r_pr, ctx) or effects
        # What a run of this paragraph has unless it says otherwise; unlike the fields
        # above, which end up describing the text as a whole, nothing carries over from
        # the run before.
        run_base: dict[str, Any] = {
            "size": 11.0,
            "family": "Calibri",
            "bold": False,
            "italic": False,
            "color": default_color,
        }
        if def_r_pr is not None:
            run_base = _run_style(def_r_pr, run_base, ctx)
        own_align = _ALGN_MAP.get(p_pr.get("algn", "")) if p_pr is not None else None
        line: dict[str, Any] = {"align": own_align or "left", "runs": []}
        styled.append(line)
        parts: list[str] = []
        for r_el in _paragraph_items(p_el):
            if local_name(r_el.tag) in ("oMathPara", "oMath"):
                equation = _equation_run(r_el, run_base, ctx)
                if equation is not None:
                    parts.append(equation["text"])
                    line["runs"].append(equation)
                continue
            if local_name(r_el.tag) == "br":
                lines.append("".join(parts))
                parts = []
                line = {"align": line["align"], "runs": []}
                styled.append(line)
                continue
            if local_name(r_el.tag) not in ("r", "fld"):
                continue
            r_pr = child(r_el, "rPr")
            if r_pr is not None:
                sz = _int_attr(r_pr, "sz")
                if sz:
                    font_sz = max(6, sz // 100)
                face = _pick_typeface(r_pr)
                if face:
                    font_fam = face
                if "b" in r_pr.attrib:
                    bold = _bool_attr(r_pr, "b")
                if "i" in r_pr.attrib:
                    italic = _bool_attr(r_pr, "i")
                res = first_color(child(r_pr, "solidFill"), ctx.theme)
                if res is not None:
                    txt_col = res[0]
                effects = _text_effects(r_pr, ctx) or effects
            t_el = child(r_el, "t")
            if t_el is not None and t_el.text:
                parts.append(t_el.text)
                line["runs"].append({"text": t_el.text, **_run_style(r_pr, run_base, ctx)})
        lines.append("".join(parts))

    return _ParsedTextStyle(
        text="\n".join(lines),
        font_size=font_sz,
        font_family=font_fam,
        text_color=txt_col,
        bold=bold,
        italic=italic,
        align=align,
        valign=valign,
        upright=upright,
        vert=vert,
        insets=insets,
        wrap=wrap,
        effects=effects,
        lines=styled,
    )


_KIND_BY_PRESET = {
    "roundRect": "roundRect",
    "flowChartAlternateProcess": "roundRect",
    "ellipse": "oval",
    "oval": "oval",
    "line": "line",
    "straightConnector1": "line",
    "rightArrow": "arrow",
    "arrow": "arrow",
}


def _parse_sp(
    el: ET.Element,
    ctx: DrawingContext,
    group_fill: DmlFill | None,
    connector: bool,
) -> FloatingObject:
    obj_id, name, c_nv_sp = _nv_props(el, "Connector" if connector else "Shape")
    sp_pr = child(el, "spPr")
    style = child(el, "style")

    geometry, adj, custom = parse_shape_geometry(sp_pr)

    obj = FloatingObject(id=obj_id, name=name, geometry=geometry, geometry_adj=adj)
    obj.custom_path = custom

    # Fill: explicit spPr fill, else the style's fillRef + theme fillStyleLst (idx 0 = no fill).
    if connector:
        fill: DmlFill | None = None
    else:
        fill = resolve_shape_fill(
            sp_pr,
            style,
            ctx.theme,
            group_fill=group_fill,
            media_resolver=ctx.read_rel_bytes,
            theme_fmt=ctx.theme_fmt,
        )
    _apply_fill(obj, fill)
    _apply_line(obj, sp_pr, style, ctx)
    eff = parse_effect_lst(sp_pr, ctx.theme, style=style, theme_fmt=ctx.theme_fmt)
    if eff is not None:
        if eff.outer_shadow is not None:
            obj.shadow = dict(eff.outer_shadow)
        if eff.glow is not None:
            obj.glow = dict(eff.glow)

    xf = element_xfrm(el)
    if xf is not None:
        obj.flip_h, obj.flip_v = xf.flip_h, xf.flip_v
        obj.rotation = xf.rot / 60000.0
        if xf.rot and (xf.cx > 0 or xf.cy > 0):
            obj.xfrm_size = (xf.cx / EMU_PER_PX, xf.cy / EMU_PER_PX)

    font_ref = first_color(_style_ref(style, "fontRef")[1], ctx.theme)
    ts = _parse_text(el, ctx, font_ref[0] if font_ref else "#000000")
    obj.text = ts.text
    obj.font_size = ts.font_size
    obj.font_family = ts.font_family
    obj.text_color = ts.text_color
    obj.text_bold = ts.bold
    obj.text_italic = ts.italic
    obj.text_align = ts.align
    obj.text_valign = ts.valign
    obj.text_upright = ts.upright
    obj.text_vert = ts.vert
    obj.text_insets = ts.insets
    obj.text_wrap = ts.wrap
    obj.text_effects = ts.effects
    obj.text_runs = make_text_runs(obj, ts.lines)

    is_tb = _bool_attr(c_nv_sp, "txBox")
    white = obj.fill_type == "solid" and obj.fill_color.upper() in ("#FFFFFF", "#FFF")
    if connector:
        obj.kind = "line"
    elif is_tb or (geometry == "rect" and obj.text and (white or obj.fill_type == "none")):
        obj.kind = "textbox"
    else:
        obj.kind = _KIND_BY_PRESET.get(geometry, "rect")
    return obj


#: What the Selection pane changes: written into the file's own drawing part when nothing
#: else changed (``xlsx_drawing_patch``).
PANE_ATTRS = ("name", "hidden", "z_index")

_SIGNATURE_ATTRS = (
    "id",
    "hyperlink",
    "name",
    "hidden",
    "kind",
    "from_point",
    "to_point",
    "text",
    "text_color",
    "font_size",
    "font_family",
    "fill_color",
    "fill_alpha",
    "fill_type",
    "gradient_stops",
    "gradient_angle",
    "gradient_type",
    "gradient_fill_to_rect",
    "pattern",
    "pattern_bg",
    "pattern_bg_alpha",
    "blip_tile",
    "line_color",
    "line_alpha",
    "line_width",
    "line_visible",
    "line_dash",
    "line_custom_dash",
    "line_cap",
    "line_join",
    "line_cmpd",
    "head_end",
    "tail_end",
    "head_end_spec",
    "tail_end_spec",
    "shadow",
    "glow",
    "geometry",
    "geometry_adj",
    "custom_path",
    "flip_h",
    "flip_v",
    "rotation",
    "text_bold",
    "text_italic",
    "text_align",
    "text_valign",
    "text_upright",
    "text_vert",
    "text_insets",
    "text_wrap",
    "text_runs",
    "text_effects",
    "xfrm_size",
    "z_index",
)


def _freeze(v: object) -> object:
    if isinstance(v, dict):
        return tuple(sorted((str(k), _freeze(val)) for k, val in v.items()))
    if isinstance(v, (list, tuple)):
        return tuple(_freeze(item) for item in v)
    return v


#: Chart settings that follow the cells, which are refreshed after every edit.
_CHART_VALUES = frozenset({"cats", "catGroups", "source", "embedded_workbook"})
_SERIES_VALUES = frozenset({"name", "vals", "xs", "sizes"})


def _chart_look(data: object) -> object:
    """What a person chose about a chart: its type, layout, titles and colours."""
    if not isinstance(data, dict):
        return None
    look = {k: v for k, v in data.items() if k not in _CHART_VALUES and k != "series"}
    axis = (data.get("ax") or {}).get("c") or {}
    if axis.get("date"):  # the dates themselves follow the cells
        look["ax"] = {**data["ax"], "c": {k: v for k, v in axis.items() if k != "num"}}
    look["series"] = [
        {k: v for k, v in series.items() if k not in _SERIES_VALUES}
        for series in data.get("series") or []
        if isinstance(series, dict)
    ]
    return _freeze(look)


def number_objects(drawings: list[FloatingObject]) -> None:
    """Give the objects of a sheet, group members included, an id of their own.

    Some programs give several objects the same id (Google Sheets writes pictures with 0).
    Commands name an object by its id, and a save finds its picture or chart by it.
    """
    every: list[FloatingObject] = []
    stack = list(reversed(drawings))
    while stack:
        obj = stack.pop()
        every.append(obj)
        stack.extend(reversed(obj.children))
    last = max((o.id for o in every), default=0)
    seen: set[int] = set()
    for obj in every:
        if obj.id in seen:
            last += 1
            obj.id = last
        seen.add(obj.id)


def drawings_signature(
    drawings: list[FloatingObject] | None, without: Container[str] = ()
) -> tuple:
    """Fingerprint of the user-editable state of a sheet's drawings.

    The writer compares this with the fingerprint taken at load time: while it is
    unchanged, the original drawing part (with charts, SmartArt and anything else the
    model cannot express) is carried verbatim instead of being regenerated. ``without``
    leaves attributes of the objects themselves out of it.
    """
    out = []
    for obj in drawings or []:
        values = []
        for attr in _SIGNATURE_ATTRS:
            if attr in without:
                continue
            v = getattr(obj, attr, None)
            if hasattr(v, "__dataclass_fields__"):
                v = tuple(getattr(v, f) for f in v.__dataclass_fields__)
            values.append(_freeze(v))
        data = getattr(obj, "image_data", None)
        values.append(hash(data) if data else None)
        values.append(getattr(obj, "source_crop", None))
        values.append(_chart_look(getattr(obj, "chart_data", None)))
        values.append(drawings_signature(getattr(obj, "children", None)))
        out.append(tuple(values))
    return tuple(out)
