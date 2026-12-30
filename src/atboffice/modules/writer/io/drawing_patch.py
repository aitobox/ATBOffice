# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Patch an imported drawing's cached XML with the model's current state.

Imported shapes, pictures, groups and charts keep their original XML (``raw_xml``) so
markup we do not model (glow, 3D, gradients, ...) survives a save. Editing them only
changes the model, so before that XML is written back the parts the model owns are
rewritten from it: size, rotation, position, z-order, wrapping (including switching
between inline and floating), crop and alt text, for DrawingML (``w:drawing``) and
legacy VML (``w:pict``) alike. Values that did not change (within rounding) are left
untouched, so an unedited drawing is written back byte-for-byte.

Fill and outline are resolved from themes and styles when read, so comparing them
with the XML would rewrite unedited objects. Commands that change them record it with
:func:`mark_raw_edit`, and only those aspects are patched.
"""

from __future__ import annotations

from typing import Any

from atboffice.modules.writer.io.vml_style import (
    DML_ARROW_TO_VML,
    NS_W10,
    VML_LENGTH_KEYS,
    VML_POS_H_ALIGN,
    VML_POS_H_REL,
    VML_POS_V_ALIGN,
    VML_POS_V_REL,
    WRAP_MODE_TO_VML,
    find_w10_wrap,
    join_vml_style,
    split_vml_style,
    vml_css_length_pt,
    vml_float_properties,
    vml_own_points,
    vml_points_origin,
    vml_rotation_deg,
)
from atboffice.modules.writer.models.drawing import WrapMode, WrapSide
from atboffice.modules.writer.models.picture_style import saved_luminance
from atboffice.vfs import etree as ET

NS_WP = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
NS_WP14 = "http://schemas.microsoft.com/office/word/2010/wordprocessingDrawing"
NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
NS_PIC = "http://schemas.openxmlformats.org/drawingml/2006/picture"
NS_V = "urn:schemas-microsoft-com:vml"
NS_O = "urn:schemas-microsoft-com:office:office"

# raw_data key listing the aspects (see FILL, LINE_*) edited since the drawing was read.
RAW_EDITS_KEY = "_raw_edits"
# raw_data key of a shape made wider to fit its text: its width in the file and the new one.
FITTED_WIDTH_KEY = "_fitted_width"
FILL = "fill"
LINE_COLOR = "line_color"
LINE_WIDTH = "line_width"
LINE_DASH = "line_dash"
LINE_ENDS = "line_ends"
NAME = "name"
EFFECTS = "effects"
FLIP = "flip"
TEXT_ANCHOR = "text_anchor"
LUMINANCE = "luminance"
PICTURE = "picture"  # written by DocxWriter, which owns the media parts

_WRAP_TAGS = ("wrapNone", "wrapSquare", "wrapTight", "wrapThrough", "wrapTopAndBottom")
_WRAP_TAG_MODE = {
    "wrapSquare": WrapMode.SQUARE,
    "wrapTight": WrapMode.TIGHT,
    "wrapThrough": WrapMode.THROUGH,
    "wrapTopAndBottom": WrapMode.TOP_BOTTOM,
}
_MODE_WRAP_TAG = {mode: tag for tag, mode in _WRAP_TAG_MODE.items()}
_WRAP_SIDE_TEXT = {
    WrapSide.BOTH: "bothSides",
    WrapSide.LEFT: "left",
    WrapSide.RIGHT: "right",
    WrapSide.LARGEST: "largest",
}
_FILL_TAGS = ("noFill", "solidFill", "gradFill", "blipFill", "pattFill", "grpFill")
_DASH_VAL = {
    "solid": "solid",
    "dot": "sysDot",
    "sysDot": "sysDot",
    "sysDash": "sysDash",
    "dash": "dash",
    "lgDash": "lgDash",
    "dashDot": "dashDot",
    "sysDashDot": "sysDashDot",
    "lgDashDot": "lgDashDot",
    "dashDotDot": "lgDashDotDot",
    "lgDashDotDot": "lgDashDotDot",
    "sysDashDotDot": "sysDashDotDot",
}
_VML_DASH = {
    "solid": "solid",
    "dot": "shortdot",
    "sysDot": "shortdot",
    "sysDash": "shortdash",
    "dash": "dash",
    "lgDash": "longdash",
    "dashDot": "dashdot",
    "lgDashDot": "longdashdot",
    "dashDotDot": "longdashdotdot",
    "lgDashDotDot": "longdashdotdot",
}
_VML_SHAPE_TAGS = frozenset(
    {"shape", "rect", "roundrect", "oval", "line", "polyline", "group", "image", "arc", "curve"}
)
_VML_FLOAT_KEYS = (
    "position",
    "left",
    "top",
    "margin-left",
    "margin-top",
    "z-index",
    "mso-position-horizontal",
    "mso-position-horizontal-relative",
    "mso-position-vertical",
    "mso-position-vertical-relative",
)

_EMU_PER_PT = 12700
_TOL_EMU = 635  # 0.05 pt: below this a difference is EMU -> pt -> EMU rounding


def pt_to_emu(pt: float) -> int:
    return int(round(float(pt) * _EMU_PER_PT))


def _differs(raw: str | None, value: int, tol: int = _TOL_EMU) -> bool:
    try:
        return abs(int(raw or "0") - value) > tol
    except ValueError:
        return True


def _local(tag: Any) -> str:
    return str(tag).rsplit("}", 1)[-1]


def _patch_axis(container: Any, axis: str, pos: Any) -> None:
    """Rewrite ``wp:positionH``/``wp:positionV`` when the model position changed."""
    el = container.find(f"{{{NS_WP}}}position{axis}")
    if el is None or pos is None:
        return
    align = el.find(f"{{{NS_WP}}}align")
    off = el.find(f"{{{NS_WP}}}posOffset")
    pct = el.find(f"{{{NS_WP14}}}pctPos{axis}Offset")
    if pos.align:
        same_rel = not pos.rel or el.get("relativeFrom") == pos.rel
        if align is not None and (align.text or "") == pos.align and same_rel:
            return
        new_kind, new_text = "align", pos.align
    elif pos.percent is not None:
        val = int(round(float(pos.percent) * 1000))
        if pct is not None and not _differs(pct.text, val, tol=0):
            return
        new_kind, new_text = "pct", str(val)
    else:
        emu = pt_to_emu(pos.offset)
        if off is not None and not _differs(off.text, emu):
            if not pos.rel or el.get("relativeFrom") == pos.rel:
                return
        new_kind, new_text = "offset", str(emu)
    for child in list(el):
        el.remove(child)
    if pos.rel:
        el.set("relativeFrom", pos.rel)
    if new_kind == "align":
        ET.SubElement(el, f"{{{NS_WP}}}align").text = new_text
    elif new_kind == "pct":
        tag = f"{{{NS_WP14}}}pctPos{axis}Offset"
        ET.SubElement(el, tag, nsmap={"wp14": NS_WP14}).text = new_text
    else:
        ET.SubElement(el, f"{{{NS_WP}}}posOffset").text = new_text


def mark_raw_edit(item: Any, *aspects: str) -> None:
    """Record that ``aspects`` (FILL, LINE_COLOR, ...) of ``item`` were edited."""
    raw = getattr(item, "raw_data", None)
    if not isinstance(raw, dict):
        raw = {}
        item.raw_data = raw
    raw[RAW_EDITS_KEY] = sorted(set(raw.get(RAW_EDITS_KEY, ())) | set(aspects))


def _raw_edits(item: Any) -> set[str]:
    raw = getattr(item, "raw_data", None)
    return set(raw.get(RAW_EDITS_KEY, ())) if isinstance(raw, dict) else set()


def _hex(color: Any, default: str = "000000") -> str:
    text = str(color or "").lstrip("#").upper()
    return text if len(text) == 6 else default


# --- DrawingML -------------------------------------------------------------------


def _wp(tag: str) -> str:
    return f"{{{NS_WP}}}{tag}"


def _a(tag: str) -> str:
    return f"{{{NS_A}}}{tag}"


def _xml_wrap(container: Any) -> tuple[Any | None, WrapMode]:
    """The anchor's wrap element and the mode the reader derives from it."""
    for child in container:
        if isinstance(child.tag, str) and child.tag.startswith(f"{{{NS_WP}}}"):
            name = _local(child.tag)
            if name in _WRAP_TAGS:
                if name == "wrapNone":
                    behind = container.get("behindDoc", "0") in ("1", "true")
                    return child, WrapMode.BEHIND if behind else WrapMode.IN_FRONT
                return child, _WRAP_TAG_MODE[name]
    return None, WrapMode.SQUARE


def _new_wrap_elem(fp: Any) -> Any:
    tag = _MODE_WRAP_TAG.get(fp.wrap, "wrapNone")
    el = ET.Element(_wp(tag))
    if tag in ("wrapSquare", "wrapTight", "wrapThrough"):
        el.set("wrapText", _WRAP_SIDE_TEXT.get(fp.side, "bothSides"))
    if tag in ("wrapTight", "wrapThrough"):
        el.append(_new_wrap_polygon(fp))
    return el


def _new_wrap_polygon(fp: Any) -> Any:
    poly_el = ET.Element(_wp("wrapPolygon"))
    poly_el.set("edited", "1" if fp.wrap_polygon_edited else "0")
    for i, (x, y) in enumerate(_polygon_units(fp)):
        pt = ET.SubElement(poly_el, _wp("start" if i == 0 else "lineTo"))
        pt.set("x", str(x))
        pt.set("y", str(y))
    return poly_el


def _polygon_units(fp: Any) -> list[tuple[int, int]]:
    """The wrap outline in the units of the file: 21600 to the object's extent."""
    outline = fp.wrap_polygon or [(0, 0), (0, 1), (1, 1), (1, 0), (0, 0)]
    return [(int(round(x * 21600)), int(round(y * 21600))) for x, y in outline]


def _patch_wrap_polygon(wrap: Any, fp: Any) -> None:
    """Write an outline whose points were edited; one left as read stays as it is."""
    if not fp.wrap_polygon:
        return
    old = next((c for c in wrap if isinstance(c.tag, str) and _local(c.tag) == "wrapPolygon"), None)
    if old is not None:
        try:
            have = [
                (int(round(float(p.get("x", 0)))), int(round(float(p.get("y", 0)))))
                for p in old
                if isinstance(p.tag, str)
            ]
        except ValueError:
            have = []
        if have == _polygon_units(fp):
            return
        old.addprevious(_new_wrap_polygon(fp))
        wrap.remove(old)
    else:
        wrap.insert(0, _new_wrap_polygon(fp))


def _insert_after(container: Any, new: Any, after: tuple[str, ...]) -> None:
    """Insert ``new`` after the last child named in ``after`` (else first)."""
    idx = 0
    for i, child in enumerate(container):
        if isinstance(child.tag, str) and _local(child.tag) in after:
            idx = i + 1
    container.insert(idx, new)


def _same_wrap(a: WrapMode, b: WrapMode) -> bool:
    """Behind / in front of text differ only in ``behindDoc``, patched separately."""
    no_wrap = (WrapMode.BEHIND, WrapMode.IN_FRONT)
    return a == b or (a in no_wrap and b in no_wrap)


def _patch_wrap(container: Any, fp: Any) -> None:
    current, mode = _xml_wrap(container)
    if not _same_wrap(mode, fp.wrap):
        new = _new_wrap_elem(fp)
        if current is not None:
            current.addprevious(new)
            current.getparent().remove(current)
        else:
            after = ("simplePos", "positionH", "positionV", "extent", "effectExtent")
            _insert_after(container, new, after)
    elif current is not None and fp.wrap in (WrapMode.SQUARE, WrapMode.TIGHT, WrapMode.THROUGH):
        side = _WRAP_SIDE_TEXT.get(fp.side, "bothSides")
        if current.get("wrapText", "bothSides") != side:
            current.set("wrapText", side)
        if fp.wrap != WrapMode.SQUARE:
            _patch_wrap_polygon(current, fp)
    # The reader's defaults for a missing attribute, so unedited anchors stay as read.
    for attr, value, default in (
        ("distT", fp.dist.top, 0.0),
        ("distB", fp.dist.bottom, 0.0),
        ("distL", fp.dist.left, 9.0),
        ("distR", fp.dist.right, 9.0),
    ):
        emu = pt_to_emu(value)
        have = container.get(attr)
        if _differs(have if have is not None else str(pt_to_emu(default)), emu):
            container.set(attr, str(emu))


def _inline_to_anchor(inline: Any, fp: Any) -> Any:
    anchor = ET.Element(_wp("anchor"))
    for attr in ("distT", "distB", "distL", "distR"):
        anchor.set(attr, "0")
    anchor.set("simplePos", "1" if fp.use_simple_pos else "0")
    anchor.set("relativeHeight", str(max(0, int(fp.z_index or 0))))
    anchor.set("behindDoc", "1" if fp.behind else "0")
    anchor.set("locked", "1" if fp.locked else "0")
    anchor.set("layoutInCell", "1" if fp.layout_in_cell else "0")
    anchor.set("allowOverlap", "1" if fp.allow_overlap else "0")
    for attr, value in inline.attrib.items():
        if not attr.startswith("dist"):
            anchor.set(attr, value)  # wp14:anchorId / editId
    simple = ET.SubElement(anchor, _wp("simplePos"))
    simple.set("x", str(pt_to_emu(fp.simple_pos[0])))
    simple.set("y", str(pt_to_emu(fp.simple_pos[1])))
    ET.SubElement(anchor, _wp("positionH")).set("relativeFrom", fp.pos_h.rel or "column")
    ET.SubElement(anchor, _wp("positionV")).set("relativeFrom", fp.pos_v.rel or "paragraph")
    children = [c for c in inline if isinstance(c.tag, str)]
    for child in children:
        if _local(child.tag) in ("extent", "effectExtent"):
            anchor.append(child)
    anchor.append(_new_wrap_elem(fp))
    for child in children:
        if _local(child.tag) not in ("extent", "effectExtent"):
            anchor.append(child)
    inline.addprevious(anchor)
    inline.getparent().remove(inline)
    return anchor


def _anchor_to_inline(anchor: Any) -> Any:
    inline = ET.Element(_wp("inline"))
    for attr in ("distT", "distB", "distL", "distR"):
        inline.set(attr, "0")
    for child in list(anchor):
        if isinstance(child.tag, str) and _local(child.tag) in (
            "extent",
            "effectExtent",
            "docPr",
            "cNvGraphicFramePr",
            "graphic",
        ):
            inline.append(child)
    anchor.addprevious(inline)
    anchor.getparent().remove(anchor)
    return inline


def _patch_crop(container: Any, item: Any) -> None:
    crop = getattr(item, "crop", None)
    graphic = container.find(_a("graphic"))
    if crop is None or graphic is None:
        return
    blip_fill = next(graphic.iter(f"{{{NS_PIC}}}blipFill"), None)
    if blip_fill is None:
        return
    src = blip_fill.find(_a("srcRect"))
    want = {
        "l": int(round(float(crop.left) * 100000)),
        "t": int(round(float(crop.top) * 100000)),
        "r": int(round(float(crop.right) * 100000)),
        "b": int(round(float(crop.bottom) * 100000)),
    }
    have = {k: (src.get(k) if src is not None else None) for k in want}
    if not any(_differs(have[k], v, tol=1) for k, v in want.items()):
        return
    if src is None:
        src = ET.Element(_a("srcRect"))
        _insert_after(blip_fill, src, ("blip",))
    for key, value in want.items():
        if value:
            src.set(key, str(value))
        else:
            src.attrib.pop(key, None)


def _patch_identity(container: Any, item: Any) -> None:
    """The object's name, when it was edited, and whether it is shown (#871)."""
    doc_pr = container.find(_wp("docPr"))
    if doc_pr is None:
        return
    if NAME in _raw_edits(item) and item.name:
        doc_pr.set("name", item.name)
    hidden = bool(getattr(item, "hidden", False))
    if (doc_pr.get("hidden") in ("1", "true")) != hidden:
        if hidden:
            doc_pr.set("hidden", "1")
        else:
            doc_pr.attrib.pop("hidden", None)


def _patch_alt_text(container: Any, item: Any) -> None:
    if not hasattr(item, "alt_text"):
        return
    doc_pr = container.find(_wp("docPr"))
    if doc_pr is None:
        return
    current = doc_pr.get("descr") or doc_pr.get("title") or ""
    alt = str(item.alt_text or "")
    if current == alt:
        return
    # Without a description the reader shows the object's name (or a generic label).
    if not current and alt in (doc_pr.get("name"), "Shape", "Embedded Object"):
        return
    if alt:
        doc_pr.set("descr", alt)
    else:
        doc_pr.attrib.pop("descr", None)
        doc_pr.attrib.pop("title", None)


def _top_props(container: Any) -> Any | None:
    """``spPr`` of the object in ``container``, or ``grpSpPr`` when that is a group.

    A drawing canvas has neither: what is found in it belongs to one of its shapes.
    """
    graphic = container.find(_a("graphic"))
    if graphic is None or any(_local(el.tag) == "wpc" for el in graphic.iterfind("*/*")):
        return None
    for el in graphic.iter():
        if isinstance(el.tag, str) and _local(el.tag) in ("spPr", "grpSpPr"):
            return el
    return None


def _top_sp_pr(container: Any) -> Any | None:
    props = _top_props(container)
    return props if props is not None and _local(props.tag) == "spPr" else None


def _solid_fill(color: Any, alpha: float = 1.0) -> Any:
    fill = ET.Element(_a("solidFill"))
    clr = ET.SubElement(fill, _a("srgbClr"))
    clr.set("val", _hex(color))
    if alpha < 1.0:
        ET.SubElement(clr, _a("alpha")).set("val", str(int(round(alpha * 100000))))
    return fill


def _replace_fill(parent: Any, new: Any, after: tuple[str, ...]) -> None:
    for child in list(parent):
        if isinstance(child.tag, str) and _local(child.tag) in _FILL_TAGS:
            parent.remove(child)
    _insert_after(parent, new, after)


def effect_list(item: Any) -> Any:
    """``a:effectLst`` for the glow and shadow of ``item``; empty for neither (#872)."""
    from atboffice.modules.writer.models.picture_style import shadow_spec

    out = ET.Element(_a("effectLst"))
    raw = getattr(item, "raw_data", None)
    glow = raw.get("glow") if isinstance(raw, dict) else None
    if isinstance(glow, dict):
        el = ET.SubElement(out, _a("glow"))
        el.set("rad", str(pt_to_emu(float(glow.get("rad", 4.0)))))
        el.append(_solid_fill(glow.get("color"), float(glow.get("alpha", 0.6)))[0])
    spec = shadow_spec(item)
    if spec is not None:
        el = ET.SubElement(out, _a("outerShdw"))
        el.set("blurRad", str(pt_to_emu(float(spec["blur"]))))
        el.set("dist", str(pt_to_emu(float(spec["dist"]))))
        el.set("dir", str(int(round(float(spec["angle"]) % 360 * 60000))))
        el.set("algn", "tl")
        el.set("rotWithShape", "0")
        el.append(_solid_fill(spec["color"], float(spec["alpha"]))[0])
    return out


#: The effects of ``a:effectLst`` in the order of the schema, and those groups only keep.
_EFFECT_ORDER = (
    "blur",
    "fillOverlay",
    "glow",
    "innerShdw",
    "outerShdw",
    "prstShdw",
    "reflection",
    "softEdge",
)
_UNSHOWN = frozenset(_EFFECT_ORDER) - {"glow", "outerShdw"}


def _patch_effects(container: Any, item: Any) -> None:
    sp_pr = _top_props(container)
    if sp_pr is None:
        return
    effects = effect_list(item)
    for old in list(sp_pr):
        if isinstance(old.tag, str) and _local(old.tag) in ("effectLst", "effectDag"):
            if _local(sp_pr.tag) == "grpSpPr":  # whose other effects Quire does not show
                kept = [el for el in old if isinstance(el.tag, str) and _local(el.tag) in _UNSHOWN]
                effects.extend(kept)
                effects[:] = sorted(effects, key=lambda el: _EFFECT_ORDER.index(_local(el.tag)))
            sp_pr.remove(old)
    # Also when empty: without a list of its own the shape takes the theme's effects.
    after = ("xfrm", "custGeom", "prstGeom", *_FILL_TAGS, "ln")
    _insert_after(sp_pr, effects, after)


def luminance_element(item: Any) -> Any | None:
    """``a:lum`` for the brightness and contrast of a picture; None when unchanged."""
    bright, contrast = saved_luminance(item)
    if abs(bright) <= 1e-6 and abs(contrast) <= 1e-6:
        return None
    lum = ET.Element(_a("lum"))
    for name, value in (("bright", bright), ("contrast", contrast)):
        if abs(value) > 1e-6:
            lum.set(name, str(int(round(value * 100000))))
    return lum


def _patch_luminance(container: Any, item: Any) -> None:
    for blip_fill in container.iter(f"{{{NS_PIC}}}blipFill"):
        blip = blip_fill.find(_a("blip"))
        if blip is None:
            continue
        for old in blip.findall(_a("lum")):
            blip.remove(old)
        new = luminance_element(item)
        if new is not None:
            ext_lst = blip.find(_a("extLst"))
            blip.append(new) if ext_lst is None else ext_lst.addprevious(new)


def _patch_text_anchor(container: Any, item: Any) -> None:
    for el in container.iter():
        if isinstance(el.tag, str) and _local(el.tag) == "bodyPr":
            el.set("anchor", str(getattr(item, "v_anchor", "t") or "t"))
            return


def _patch_fill_line(container: Any, item: Any, edits: set[str]) -> None:
    sp_pr = _top_sp_pr(container)
    if sp_pr is None:
        return
    if FILL in edits:
        fill = getattr(item, "fill", None)
        if fill is not None and getattr(fill, "kind", "none") == "solid":
            new = _solid_fill(fill.color, float(getattr(fill, "alpha", 1.0) or 1.0))
        else:
            new = ET.Element(_a("noFill"))
        _replace_fill(sp_pr, new, ("xfrm", "custGeom", "prstGeom"))
    line = getattr(item, "line", None)
    if line is None or not edits & {LINE_COLOR, LINE_WIDTH, LINE_DASH, LINE_ENDS}:
        return
    ln = sp_pr.find(_a("ln"))
    if ln is None:
        ln = ET.Element(_a("ln"))
        _insert_after(sp_pr, ln, ("xfrm", "custGeom", "prstGeom", *_FILL_TAGS))
    if LINE_COLOR in edits:
        new = _solid_fill(line.color) if line.visible else ET.Element(_a("noFill"))
        _replace_fill(ln, new, ())
    if LINE_WIDTH in edits and line.visible:
        ln.set("w", str(pt_to_emu(line.width)))
    if LINE_DASH in edits:
        for child in list(ln):
            if isinstance(child.tag, str) and _local(child.tag) in ("prstDash", "custDash"):
                ln.remove(child)
        dash = ET.Element(_a("prstDash"))
        dash.set("val", _DASH_VAL.get(str(line.dash or "solid"), "solid"))
        _insert_after(ln, dash, _FILL_TAGS)
    if LINE_ENDS in edits:
        for child in list(ln):
            if isinstance(child.tag, str) and _local(child.tag) in ("headEnd", "tailEnd"):
                ln.remove(child)
        before = (*_FILL_TAGS, "prstDash", "custDash", "round", "bevel", "miter", "headEnd")
        for tag, end in (("headEnd", line.head), ("tailEnd", line.tail)):
            if end:
                new = ET.Element(_a(tag))
                for key in ("type", "w", "len"):
                    if end.get(key):
                        new.set(key, str(end[key]))
                _insert_after(ln, new, before)


def _width_to_write(item: Any) -> float:
    """The width of ``item``, or that in the file while only its text has made it wider."""
    raw = getattr(item, "raw_data", None)
    fitted = raw.get(FITTED_WIDTH_KEY) if isinstance(raw, dict) else None
    if fitted is not None and abs(item.width - fitted[1]) < 0.01:
        return float(fitted[0])
    return float(item.width)


def _patch_container(container: Any, item: Any) -> None:
    cx, cy = pt_to_emu(_width_to_write(item)), pt_to_emu(item.height)
    extent = container.find(f"{{{NS_WP}}}extent")
    size_changed = extent is not None and (
        _differs(extent.get("cx"), cx) or _differs(extent.get("cy"), cy)
    )
    if size_changed:
        extent.set("cx", str(cx))
        extent.set("cy", str(cy))

    _patch_identity(container, item)
    fp = getattr(item, "float_pr", None)
    if _local(container.tag) == "anchor" and fp is not None:
        z = str(max(0, int(getattr(fp, "z_index", 0) or 0)))
        if container.get("relativeHeight") != z:
            container.set("relativeHeight", z)
        behind = "1" if getattr(fp, "behind", False) else "0"
        if container.get("behindDoc", "0") not in (behind, "true" if behind == "1" else "false"):
            container.set("behindDoc", behind)
        for attr, value, default in (
            ("simplePos", fp.use_simple_pos, False),
            ("locked", fp.locked, False),
            ("layoutInCell", fp.layout_in_cell, True),
            ("allowOverlap", fp.allow_overlap, True),
        ):
            raw = container.get(attr)
            have = default if raw is None else raw.strip().lower() in ("1", "true", "on")
            if have != bool(value):
                container.set(attr, "1" if value else "0")
        _patch_axis(container, "H", getattr(fp, "pos_h", None))
        _patch_axis(container, "V", getattr(fp, "pos_v", None))
        _patch_wrap(container, fp)

    # Top-level shape transform inside a:graphic (pic:spPr / wps:spPr / wpg:grpSpPr).
    graphic = container.find(f"{{{NS_A}}}graphic")
    xfrm = None
    if graphic is not None:
        xfrm = next((e for e in graphic.iter(f"{{{NS_A}}}xfrm")), None)
    if xfrm is not None:
        rot = int(round(float(getattr(item, "rotation", 0.0) or 0.0) * 60000)) % 21600000
        if _differs(xfrm.get("rot"), rot, tol=60):
            if rot:
                xfrm.set("rot", str(rot))
            else:
                xfrm.attrib.pop("rot", None)
        ext = xfrm.find(f"{{{NS_A}}}ext")
        if size_changed and ext is not None:
            ext.set("cx", str(cx))
            ext.set("cy", str(cy))

    _patch_crop(container, item)
    _patch_alt_text(container, item)
    edits = _raw_edits(item)
    if edits:
        _patch_fill_line(container, item, edits)
        if FLIP in edits and xfrm is not None:
            for attr, on in (("flipH", item.flip_h), ("flipV", item.flip_v)):
                if on:
                    xfrm.set(attr, "1")
                else:
                    xfrm.attrib.pop(attr, None)
        if EFFECTS in edits:
            _patch_effects(container, item)
        if TEXT_ANCHOR in edits:
            _patch_text_anchor(container, item)
        if LUMINANCE in edits:
            _patch_luminance(container, item)


# --- VML -------------------------------------------------------------------------


def _fmt_pt(value: float) -> str:
    return f"{round(float(value), 2):g}pt"


class _VmlStyle:
    """Ordered, editable view of a VML ``style`` attribute."""

    def __init__(self, raw: str) -> None:
        self.pairs = split_vml_style(raw)
        self.changed = False

    def get(self, key: str) -> str | None:
        return next((v for k, v in self.pairs if k == key), None)

    def length(self, key: str) -> float | None:
        raw = self.get(key)
        return vml_css_length_pt(raw) if raw is not None else None

    def set(self, key: str, value: str) -> None:
        for i, (k, v) in enumerate(self.pairs):
            if k == key:
                if v != value:
                    self.pairs[i] = (k, value)
                    self.changed = True
                return
        self.pairs.append((key, value))
        self.changed = True

    def drop(self, key: str) -> None:
        kept = [(k, v) for k, v in self.pairs if k != key]
        if len(kept) != len(self.pairs):
            self.pairs = kept
            self.changed = True

    def set_length(self, key: str, value: float) -> None:
        current = self.length(key)
        if current is None or abs(current - float(value)) > 0.05:
            self.set(key, _fmt_pt(value))

    def props(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for k, v in self.pairs:
            if k in VML_LENGTH_KEYS:
                length = vml_css_length_pt(v)
                if length is not None:
                    out[k] = length
                continue
            try:
                out[k] = float(v)
            except ValueError:
                out[k] = v
        return out


def _patch_vml_points(shape: Any, style: _VmlStyle, item: Any) -> None:
    """Move and resize a ``v:line`` or ``v:polyline`` by the corners it is placed by (#1156)."""
    points = vml_own_points(shape)
    polyline = _local(shape.tag) == "polyline"
    fp = getattr(item, "float_pr", None)
    axes: list[list[float]] = []
    changed = False
    for k, key, size in ((0, "width", item.width), (1, "height", item.height)):
        values = [p[k] for p in points]
        low = min(values)
        span = max(values) - low
        start, scale = low, 1.0
        if polyline and style.get(key) is not None:
            style.set_length(key, size)  # the style, not the corners, says how large it is
        elif abs(max(1.0, span) - float(size)) > 0.05:  # read as 1 pt at least
            if span > 0:
                scale = float(size) / span
            elif not polyline:  # a level or upright line made to slant
                values[1] += float(size)
                changed = True
        pos = None if fp is None else (fp.pos_h, fp.pos_v)[k]
        if pos is not None and not pos.align:
            margin = _vml_margin(style, "HV"[k])
            if abs(margin + low - float(pos.offset)) > 0.05:
                start = float(pos.offset) - margin
        if start != low or scale != 1.0:
            changed = True
            values = [start + (v - low) * scale for v in values]
        axes.append(values)
    if not changed:
        return
    pairs = [f"{_fmt_pt(x)},{_fmt_pt(y)}" for x, y in zip(*axes, strict=True)]
    if polyline:
        shape.set("points", ",".join(pairs))
    else:
        shape.set("from", pairs[0])
        shape.set("to", pairs[1])


def _vml_margin(style: _VmlStyle, axis: str) -> float:
    """Where the style alone puts a shape on ``axis``, "H" or "V"."""
    keys = ("margin-left", "left") if axis == "H" else ("margin-top", "top")
    return next((v for v in map(style.length, keys) if v is not None), 0.0)


def _patch_vml_position(
    style: _VmlStyle,
    axis: str,
    pos: Any,
    rel_map: dict[str, str],
    valid_align: frozenset[str],
    origin: float = 0.0,
) -> None:
    key = "horizontal" if axis == "H" else "vertical"
    margin = "margin-left" if axis == "H" else "margin-top"
    reverse = {v: k for k, v in rel_map.items()}
    cur_rel = rel_map.get(style.get(f"mso-position-{key}-relative") or "text")
    if pos.rel and pos.rel != cur_rel and pos.rel in reverse:
        style.set(f"mso-position-{key}-relative", reverse[pos.rel])
    if pos.align:
        style.set(f"mso-position-{key}", pos.align)
        return
    wanted = float(pos.offset) - origin  # what the corners of a line do not say themselves
    if abs(_vml_margin(style, axis) - wanted) > 0.05:
        style.set(margin, _fmt_pt(wanted))
    # An aligned position the model no longer has (the object was moved) becomes absolute.
    if style.get(f"mso-position-{key}") in valid_align:
        style.set(f"mso-position-{key}", "absolute")


def _patch_vml_wrap(shape: Any, style: _VmlStyle, fp: Any) -> None:
    current = vml_float_properties(style.props(), shape)
    wrap_el = find_w10_wrap(shape)
    if fp.wrap != current.wrap or (fp.wrap in WRAP_MODE_TO_VML and fp.side != current.side):
        vml_type = WRAP_MODE_TO_VML.get(fp.wrap)
        if vml_type is None:  # in front of / behind text: no wrapping
            if wrap_el is not None:
                shape.remove(wrap_el)
        else:
            if wrap_el is None:
                wrap_el = ET.SubElement(shape, f"{{{NS_W10}}}wrap", nsmap={"w10": NS_W10})
            wrap_el.set("type", vml_type)
            if fp.side != WrapSide.BOTH:
                wrap_el.set("side", str(fp.side.value))
            else:
                wrap_el.attrib.pop("side", None)
    z = int(fp.z_index or 0)
    behind = fp.wrap == WrapMode.BEHIND or bool(fp.behind)
    if behind != (current.z_index < 0) or (not behind and z != current.z_index):
        z_abs = abs(z) or abs(current.z_index) or 1
        style.set("z-index", str(-z_abs if behind else z_abs))
    for side in ("top", "bottom", "left", "right"):
        want = float(getattr(fp.dist, side))
        if abs(want - float(getattr(current.dist, side))) > 0.05:
            style.set(f"mso-wrap-distance-{side}", _fmt_pt(want))


def _patch_vml_fill_line(shape: Any, item: Any, edits: set[str]) -> None:
    if FILL in edits:
        fill = getattr(item, "fill", None)
        if fill is not None and getattr(fill, "kind", "none") == "solid":
            shape.set("filled", "t")
            shape.set("fillcolor", f"#{_hex(fill.color)}")
        else:
            shape.set("filled", "f")
    line = getattr(item, "line", None)
    if line is None:
        return
    if LINE_COLOR in edits:
        if line.visible:
            shape.set("stroked", "t")
            shape.set("strokecolor", f"#{_hex(line.color)}")
        else:
            shape.set("stroked", "f")
    if LINE_WIDTH in edits and line.visible:
        shape.set("strokeweight", _fmt_pt(line.width))
    if not edits & {LINE_DASH, LINE_ENDS}:
        return
    stroke = shape.find(f"{{{NS_V}}}stroke")
    if stroke is None:
        stroke = ET.SubElement(shape, f"{{{NS_V}}}stroke")
    if LINE_DASH in edits:
        stroke.set("dashstyle", _VML_DASH.get(str(line.dash or "solid"), "solid"))
    if LINE_ENDS in edits:
        for side, end in (("start", line.head), ("end", line.tail)):
            for part in ("", "width", "length"):
                stroke.attrib.pop(f"{side}arrow{part}", None)
            if end:
                stroke.set(f"{side}arrow", DML_ARROW_TO_VML.get(end.get("type", ""), "block"))


def _patch_vml_shape(shape: Any, item: Any) -> None:
    style = _VmlStyle(shape.get("style", ""))
    if vml_own_points(shape):
        _patch_vml_points(shape, style, item)
    else:
        style.set_length("width", _width_to_write(item))
        style.set_length("height", item.height)
    rotation = round(float(getattr(item, "rotation", 0.0) or 0.0), 2) % 360.0
    if abs(vml_rotation_deg(style.get("rotation")) - rotation) > 0.05:
        if rotation:
            style.set("rotation", f"{rotation:g}")
        else:
            style.drop("rotation")
    if (style.get("visibility") == "hidden") != bool(getattr(item, "hidden", False)):
        if item.hidden:
            style.set("visibility", "hidden")
        else:
            style.drop("visibility")
    fp = getattr(item, "float_pr", None)
    if fp is None:
        for key in _VML_FLOAT_KEYS:  # inline: drop the floating placement
            style.drop(key)
        wrap_el = find_w10_wrap(shape)
        if wrap_el is not None:
            shape.remove(wrap_el)
    else:
        floating = style.get("position") == "absolute" or any(
            style.get(k) is not None for k in ("margin-left", "margin-top")
        )
        if not floating:
            style.set("position", "absolute")
        own_x, own_y = vml_points_origin(shape)
        _patch_vml_position(style, "H", fp.pos_h, VML_POS_H_REL, VML_POS_H_ALIGN, own_x)
        _patch_vml_position(style, "V", fp.pos_v, VML_POS_V_REL, VML_POS_V_ALIGN, own_y)
        _patch_vml_wrap(shape, style, fp)
    if style.changed:
        shape.set("style", join_vml_style(style.pairs))
    edits = _raw_edits(item)
    if edits:
        _patch_vml_fill_line(shape, item, edits)
    if hasattr(item, "alt_text"):
        imagedata = shape.find(f"{{{NS_V}}}imagedata")
        title = imagedata.get(f"{{{NS_O}}}title") if imagedata is not None else None
        alt = str(item.alt_text or "")
        if (title or shape.get("alt") or "") != alt:
            if imagedata is not None and title is not None:
                imagedata.set(f"{{{NS_O}}}title", alt)
            else:
                shape.set("alt", alt)


def _top_vml_shape(pict: Any) -> Any | None:
    """The first VML shape directly inside ``w:pict`` / ``w:object`` (not in a group)."""
    for child in pict:
        if (
            isinstance(child.tag, str)
            and child.tag.startswith(f"{{{NS_V}}}")
            and _local(child.tag) in _VML_SHAPE_TAGS
        ):
            return child
    return None


def patch_drawing_geometry(elem: Any, item: Any) -> None:
    """Patch the ``wp:inline``/``wp:anchor`` and VML shapes of ``item`` in ``elem``.

    Drawings in the text of a shape are objects of their own and stay as they are (#1001).

    Also switches a DrawingML container between inline and floating when the
    model's wrapping changed that way. ``mc:AlternateContent`` branches are all patched.
    """
    fp = getattr(item, "float_pr", None)
    for container in list(elem.iter()):
        if not isinstance(container.tag, str):
            continue
        name = _local(container.tag)
        if name in ("inline", "anchor", "pict", "object") and any(
            _local(a.tag) == "txbxContent" for a in container.iterancestors()
        ):
            continue
        if name in ("inline", "anchor") and container.tag.startswith(f"{{{NS_WP}}}"):
            if name == "inline" and fp is not None and container.getparent() is not None:
                container = _inline_to_anchor(container, fp)
            elif name == "anchor" and fp is None and container.getparent() is not None:
                container = _anchor_to_inline(container)
            _patch_container(container, item)
        elif name in ("pict", "object") and container.tag.endswith(f"}}{name}"):
            if any(_local(a.tag) == "Fallback" for a in container.iterancestors()):
                continue  # the model came from the DrawingML choice; keep the fallback as is
            shape = _top_vml_shape(container)
            if shape is not None:
                _patch_vml_shape(shape, item)
