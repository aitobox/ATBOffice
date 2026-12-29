# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Shape, picture, table, and group XML serialization for PresentationML."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import replace

from atboffice.drawing.effect_list import merged_effects_xml
from atboffice.modules.presentation.io.alternate_content import NS_MC, render_preserved
from atboffice.modules.presentation.io.group_space import child_space, writing_members
from atboffice.modules.presentation.io.pptx_links import decorate_cnvpr
from atboffice.modules.presentation.io.source_cells import cell_direction, kept_cell_properties
from atboffice.modules.presentation.io.source_objects import OBJECT_FRAMES
from atboffice.modules.presentation.io.table_row_heights import (
    stored_frame_height,
    stored_row_height,
)
from atboffice.modules.presentation.io.writer_text import WRITE_MATH, text_body_to_xml
from atboffice.modules.presentation.io.xml_utils import (
    color_to_xml,
    escape_xml,
    fill_to_xml,
    geometry_to_xml,
    line_to_xml,
    pt_to_emu,
    shadow_to_xml,
    transform_to_xml,
)
from atboffice.modules.presentation.models.designs import DesignTemplate
from atboffice.modules.presentation.models.shape import Shape

NS_A14 = "http://schemas.microsoft.com/office/drawing/2010/main"
NS_P14 = "http://schemas.microsoft.com/office/powerpoint/2010/main"
#: The extension of ``p:nvPr`` that holds ``p14:media``.
MEDIA_EXT_URI = "{DAA4B4D4-6D71-4841-9C94-3DE7FCFB9230}"
NS_OLE = "http://schemas.openxmlformats.org/presentationml/2006/ole"

#: What the media resolver is asked for to embed or link the file of an object.
OLE_KEY = "ole:"


def non_visual_properties_to_xml(
    shape_id: str,
    shape: Shape,
    tag: str = "p:cNvPr",
) -> str:
    """Generate common non-visual drawing properties XML (<p:cNvPr>)."""
    name = escape_xml(shape.name or f"Shape {shape_id}")
    attrs = [f'id="{shape_id}"', f'name="{name}"']
    if shape.hidden:
        attrs.append('hidden="1"')
    return f"<{tag} {' '.join(attrs)}/>"


def _placeholder_xml(shape: Shape) -> str:
    """``<p:ph>`` for a shape that fills a placeholder, else ""."""
    ph = shape.placeholder
    if not ph:
        return ""
    ph_attrs = []
    if ph.type and ph.type != "obj":
        ph_attrs.append(f'type="{ph.type}"')
    if ph.sz:
        ph_attrs.append(f'sz="{escape_xml(ph.sz)}"')
    if ph.idx:
        ph_attrs.append(f'idx="{ph.idx}"')
    attr_str = f" {' '.join(ph_attrs)}" if ph_attrs else ""
    return f"<p:ph{attr_str}/>"


def placeholder_nv_to_xml(shape: Shape) -> str:
    """Generate placeholder container XML (<p:nvPr><p:ph .../></p:nvPr>)."""
    ph_xml = _placeholder_xml(shape)
    return f"<p:nvPr>{ph_xml}</p:nvPr>" if ph_xml else "<p:nvPr/>"


def _effect_style_xml(shape: Shape) -> str:
    """``<p:style>`` that only names the theme effect; fill and line are always written out."""
    if not shape.effect_ref or shape.shadow is not None:
        return ""
    none = '<a:scrgbClr r="0" g="0" b="0"/>'
    return (
        f'<p:style><a:lnRef idx="0">{none}</a:lnRef><a:fillRef idx="0">{none}</a:fillRef>'
        f'<a:effectRef idx="{shape.effect_ref}">{none}</a:effectRef>'
        '<a:fontRef idx="none"/></p:style>'
    )


def _line_is_inherited(shape: Shape) -> bool:
    """True when a placeholder's outline is still the one its layout or master gives it."""
    inherited = getattr(shape, "_inherited_line", None)
    return (
        shape.placeholder is not None
        and inherited is not None
        and shape.line is not None
        and shape.line.to_dict() == inherited
    )


def shape_properties_to_xml(
    shape: Shape,
    design: DesignTemplate | None = None,
    tag: str = "p:spPr",
    media_resolver: Callable[[str], str] | None = None,
) -> str:
    """Generate DrawingML shape properties element (<p:spPr>)."""
    # Strict schema order: xfrm -> prstGeom/custGeom -> fill -> ln -> effectLst
    xfrm_xml = transform_to_xml(shape, "a:xfrm")
    geom_xml = geometry_to_xml(shape)
    embed_rid: str | None = None
    if (
        shape.fill is not None
        and shape.fill.type == "img"
        and media_resolver is not None
        and shape.fill.image_path
    ):
        embed_rid = media_resolver(shape.fill.image_path)
    fill_xml = fill_to_xml(shape.fill, design=design, embed_rid=embed_rid)
    line_xml = "" if _line_is_inherited(shape) else line_to_xml(shape.line, design=design)
    shadow_xml = shadow_to_xml(
        shape.shadow, design=design, glow=getattr(shape, "glow", None), kept=shape.effects
    )

    xml_3d = (getattr(shape, "scene3d", None) or {}).get("xml", "")

    return f"<{tag}>{xfrm_xml}{geom_xml}{fill_xml}{line_xml}{shadow_xml}{xml_3d}</{tag}>"


_TBL_FLAGS = ("firstRow", "firstCol", "lastRow", "lastCol", "bandRow", "bandCol")


def _cell_border_xml(tag: str, line: dict | None, design: DesignTemplate | None) -> str:
    if not isinstance(line, dict):
        return ""
    width = float(line.get("w") or 0.0)
    if width <= 0 or not line.get("c"):
        return f"<{tag}><a:noFill/></{tag}>"
    dash = line.get("dash") or "solid"
    cmpd = line.get("cmpd") or ("dbl" if dash == "double" else "")
    dash_val = "solid" if dash == "double" else dash
    cmpd_attr = f' cmpd="{escape_xml(str(cmpd))}"' if cmpd and cmpd != "sng" else ""
    dash_xml = f'<a:prstDash val="{escape_xml(dash_val)}"/>' if dash_val != "custom" else ""
    return (
        f'<{tag} w="{pt_to_emu(width)}"{cmpd_attr}>'
        f"<a:solidFill>{color_to_xml(line['c'], None, design)}</a:solidFill>"
        f"{dash_xml}</{tag}>"
    )


def _cell_properties_xml(cell: dict, design: DesignTemplate | None) -> str:
    """The cell's own <a:tcPr>: as it was loaded, with the changes made since."""
    return kept_cell_properties(cell, lambda c: _new_cell_properties_xml(c, design)) or (
        _new_cell_properties_xml(cell, design)
    )


def _new_cell_properties_xml(cell: dict, design: DesignTemplate | None) -> str:
    """Serialize the cell's own <a:tcPr> (style-derived values are not baked in)."""
    own = cell.get("own")
    if own is None:
        # Cells created in-app: every fill/border on them is their own.
        own = {"fill": bool(cell.get("fill")), "bd": list((cell.get("bd") or {}).keys())}
    parts: list[str] = []
    bd = cell.get("bd") or {}
    for side, tag in (("l", "a:lnL"), ("r", "a:lnR"), ("t", "a:lnT"), ("b", "a:lnB")):
        if side in own.get("bd", []):
            parts.append(_cell_border_xml(tag, bd.get(side), design))
    fill = cell.get("fill")
    if own.get("fill") and isinstance(fill, dict):
        if fill.get("t") == "solid" and fill.get("c"):
            parts.append(
                f"<a:solidFill>{color_to_xml(fill['c'], fill.get('a'), design)}</a:solidFill>"
            )
        elif fill.get("t") == "none":
            parts.append("<a:noFill/>")
    tx = cell.get("tx")
    anchor = getattr(tx, "anchor", None) if tx is not None else None
    attrs = "".join(
        f' {name}="{pt_to_emu(value)}"'
        for name, value in zip(("marL", "marT", "marR", "marB"), cell.get("mar") or ())
    )
    vert = cell_direction(cell)
    attrs += f' vert="{vert}"' if vert else ""
    attrs += f' anchor="{anchor}"' if anchor in ("ctr", "b") else ""
    return f"<a:tcPr{attrs}>{''.join(parts)}</a:tcPr>" if parts else f"<a:tcPr{attrs}/>"


def _cell_attrs(cell: dict) -> str:
    attrs: list[str] = []
    for key, attr in (("gs", "gridSpan"), ("rs", "rowSpan")):
        try:
            span = int(cell.get(key) or 1)
        except (TypeError, ValueError):
            span = 1
        if span > 1:
            attrs.append(f'{attr}="{span}"')
    for key, attr in (("hm", "hMerge"), ("vm", "vMerge")):
        if cell.get(key):
            attrs.append(f'{attr}="1"')
    return (" " + " ".join(attrs)) if attrs else ""


def _table_properties_xml(tbl_data: dict) -> str:
    if not any(flag in tbl_data for flag in _TBL_FLAGS):
        flags = {"firstRow": True, "bandRow": True}  # defaults for tables created in-app
    else:
        flags = {flag: bool(tbl_data.get(flag)) for flag in _TBL_FLAGS}
    attrs = "".join(f' {flag}="1"' for flag in _TBL_FLAGS if flags.get(flag))
    # CT_TableProperties: fill and effects, then the style, then extensions.
    kept = [str(xml) for xml in tbl_data.get("pr") or ()]
    after = [xml for xml in kept if re.match(r"<(\w+:)?extLst\b", xml)]
    inner = "".join(xml for xml in kept if xml not in after)
    style_id = tbl_data.get("style_id")
    if style_id:
        inner += f"<a:tableStyleId>{escape_xml(str(style_id))}</a:tableStyleId>"
    inner += "".join(after)
    return f"<a:tblPr{attrs}>{inner}</a:tblPr>" if inner else f"<a:tblPr{attrs}/>"


def table_to_xml(
    shape: Shape,
    shape_id: str,
    design: DesignTemplate | None = None,
    lang: str = "en-US",
) -> str:
    """Serialize Table shape to PresentationML <p:graphicFrame>."""
    c_nv_pr = non_visual_properties_to_xml(shape_id, shape)
    c_nv_gframe = '<p:cNvGraphicFramePr><a:graphicFrameLocks noGrp="1"/></p:cNvGraphicFramePr>'
    tbl_data = shape.tbl or {}
    nv_pr = f"<p:nvPr>{_placeholder_xml(shape)}{tbl_data.get('ext') or ''}</p:nvPr>"
    nv_graphic_frame = f"<p:nvGraphicFramePr>{c_nv_pr}{c_nv_gframe}{nv_pr}</p:nvGraphicFramePr>"
    frame = replace(shape, h=stored_frame_height(tbl_data, shape.h))
    xfrm_xml = transform_to_xml(frame, "p:xfrm")

    cols = tbl_data.get("cols", [shape.w / 2, shape.w / 2])
    grid_xml = "".join(f'<a:gridCol w="{pt_to_emu(w)}"/>' for w in cols)

    rows_xml: list[str] = []
    for r in tbl_data.get("rows", []):
        h_emu = pt_to_emu(stored_row_height(r))
        cells_xml: list[str] = []
        for c in r.get("cells", []):
            tc_pr = _cell_properties_xml(c, design)
            tx = c.get("tx")
            if tx and cell_direction(c) and ' vert="' in tc_pr.split(">", 1)[0]:
                tx = replace(tx, vert=None)  # a cell's direction stands in its a:tcPr
            tx_xml = text_body_to_xml(tx, design=design, tag="a:txBody", lang=lang)
            if not tx_xml:
                tx_xml = (
                    "<a:txBody><a:bodyPr/><a:lstStyle/>"
                    '<a:p><a:endParaRPr lang="en-US"/></a:p></a:txBody>'
                )
            cells_xml.append(f"<a:tc{_cell_attrs(c)}>{tx_xml}{tc_pr}</a:tc>")
        rows_xml.append(f'<a:tr h="{h_emu}">{"".join(cells_xml)}</a:tr>')

    tbl_pr = _table_properties_xml(tbl_data)
    tbl_grid = f"<a:tblGrid>{grid_xml}</a:tblGrid>"
    table_content = f"<a:tbl>{tbl_pr}{tbl_grid}{''.join(rows_xml)}</a:tbl>"
    graphic = (
        "<a:graphic>"
        '<a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/table">'
        f"{table_content}"
        "</a:graphicData>"
        "</a:graphic>"
    )

    # Strict schema order: nvGraphicFramePr -> xfrm -> graphic -> extLst
    return f"<p:graphicFrame>{nv_graphic_frame}{xfrm_xml}{graphic}</p:graphicFrame>"


def chart_frame_to_xml(
    shape: Shape,
    shape_id: str,
    chart_rid: str,
) -> str:
    """Serialize Chart shape to PresentationML <p:graphicFrame>."""
    c_nv_pr = non_visual_properties_to_xml(shape_id, shape)
    c_nv_gframe = '<p:cNvGraphicFramePr><a:graphicFrameLocks noGrp="1"/></p:cNvGraphicFramePr>'
    nv_pr = placeholder_nv_to_xml(shape)
    nv_graphic_frame = f"<p:nvGraphicFramePr>{c_nv_pr}{c_nv_gframe}{nv_pr}</p:nvGraphicFramePr>"
    xfrm_xml = transform_to_xml(shape, "p:xfrm")
    graphic = (
        "<a:graphic>"
        '<a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/chart">'
        f'<c:chart xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart" '
        f'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
        f'r:id="{chart_rid}"/>'
        "</a:graphicData>"
        "</a:graphic>"
    )
    return f"<p:graphicFrame>{nv_graphic_frame}{xfrm_xml}{graphic}</p:graphicFrame>"


def _src_rect_xml(shape: Shape) -> str:
    """Serialize a picture's crop fractions as <a:srcRect> (1/1000 percent)."""
    crop = shape.crop if isinstance(shape.crop, dict) else None
    if not crop:
        return ""
    attrs = ""
    for key in ("l", "t", "r", "b"):
        val = int(round(float(crop.get(key, 0.0) or 0.0) * 100000))
        if val:
            attrs += f' {key}="{val}"'
    return f"<a:srcRect{attrs}/>" if attrs else ""


def _picture_locks_xml(shape: Shape) -> str:
    no_group = ' noGrp="1"' if shape.placeholder else ""  # as for every placeholder
    if shape.media_item and shape.media_item.is_embedded_wav:
        no_group += ' noRot="1"'
    return f'<p:cNvPicPr><a:picLocks{no_group} noChangeAspect="1"/></p:cNvPicPr>'


def picture_to_xml(
    shape: Shape,
    shape_id: str,
    embed_rid: str,
    design: DesignTemplate | None = None,
) -> str:
    """Serialize Image shape to PresentationML <p:pic>."""
    c_nv_pr = non_visual_properties_to_xml(shape_id, shape)
    c_nv_pic = _picture_locks_xml(shape)
    nv_pr = placeholder_nv_to_xml(shape)
    nv_pic_pr = f"<p:nvPicPr>{c_nv_pr}{c_nv_pic}{nv_pr}</p:nvPicPr>"

    clr = (shape.clr_change or "").lstrip("#").upper()
    blip_parts: list[str] = []
    if len(clr) == 6:
        blip_parts.append(
            f'<a:clrChange><a:clrFrom><a:srgbClr val="{clr}"/></a:clrFrom>'
            f'<a:clrTo><a:srgbClr val="{clr}"><a:alpha val="0"/></a:srgbClr></a:clrTo>'
            "</a:clrChange>"
        )
    mode = str(getattr(shape, "color_mode", "auto") or "auto").lower()
    bright = float(getattr(shape, "brightness", 0.0) or 0.0)
    contrast = float(getattr(shape, "contrast", 0.0) or 0.0)
    if mode in ("bw", "bi"):
        thresh = max(0.0, min(1.0, float(shape.bilevel_thresh)))
        blip_parts.append(f'<a:biLevel thresh="{round(thresh * 100000)}"/>')
    elif mode == "gray":
        blip_parts.append("<a:grayscl/>")
    if mode in ("washout", "wash") and abs(bright) < 1e-4 and abs(contrast) < 1e-4:
        blip_parts.append('<a:lum bright="70000" contrast="-70000"/>')
    elif abs(bright) >= 1e-4 or abs(contrast) >= 1e-4:
        b_val = int(round(max(-1.0, min(1.0, bright)) * 100000))
        c_val = int(round(max(-1.0, min(1.0, contrast)) * 100000))
        blip_parts.append(f'<a:lum bright="{b_val}" contrast="{c_val}"/>')

    blip_inner = "".join(blip_parts)
    blip = (
        f'<a:blip r:embed="{embed_rid}">{blip_inner}</a:blip>'
        if blip_inner
        else f'<a:blip r:embed="{embed_rid}"/>'
    )
    blip_fill = (
        f"<p:blipFill>{blip}{_src_rect_xml(shape)}<a:stretch><a:fillRect/></a:stretch></p:blipFill>"
    )
    sp_pr = shape_properties_to_xml(shape, design=design, tag="p:spPr")

    ext_lst_xml = ""
    if getattr(shape, "wordart", None):
        payload = escape_xml(json.dumps(shape.wordart, ensure_ascii=False))
        ext_lst_xml = (
            '<p:extLst><p:ext uri="{A7B0FF1C-4A2D-4B8E-9C1A-000000000002}">'
            '<atb:wordart xmlns:atb="http://schemas.atboffice.org/presentationml/2026/main">'
            f"{payload}</atb:wordart></p:ext></p:extLst>"
        )

    # Strict schema order: nvPicPr -> blipFill -> spPr -> style -> extLst
    return f"<p:pic>{nv_pic_pr}{blip_fill}{sp_pr}{ext_lst_xml}</p:pic>"


def media_picture_to_xml(
    shape: Shape,
    shape_id: str,
    poster_rid: str,
    media_rid: str,
    file_rid: str,
    design: DesignTemplate | None = None,
) -> str:
    """Serialize Multimedia Video/Audio Shape to PresentationML <p:pic>."""
    c_nv_name = escape_xml(shape.name or f"Media {shape_id}")
    hidden = ' hidden="1"' if shape.hidden else ""
    # PowerPoint refuses the file when the action is in the r: namespace or r:id is missing.
    c_nv_pr = (
        f'<p:cNvPr id="{shape_id}" name="{c_nv_name}"{hidden}>'
        '<a:hlinkClick r:id="" action="ppaction://media"/>'
        "</p:cNvPr>"
    )
    c_nv_pic = _picture_locks_xml(shape)
    item = shape.media_item
    media_tag = "a:audioFile" if (item and item.is_audio) else "a:videoFile"
    media_ref = f'<{media_tag} r:link="{file_rid}"/>' if file_rid else ""
    p14_media = (
        f'<p:extLst><p:ext uri="{MEDIA_EXT_URI}">'
        f'<p14:media xmlns:p14="{NS_P14}" r:embed="{media_rid}"/>'
        "</p:ext></p:extLst>"
    )
    if item and item.is_embedded_wav:
        # The sound is in the audio relationship itself; there is no p14:media beside it.
        wav_name = f' name="{escape_xml(item.embed_name)}"' if item.embed_name else ""
        media_ref = f'<a:wavAudioFile r:embed="{file_rid}"{wav_name}/>'
        p14_media = ""
    # Strict schema order: ph -> audioFile/videoFile -> extLst
    nv_pr = f"<p:nvPr>{_placeholder_xml(shape)}{media_ref}{p14_media}</p:nvPr>"
    nv_pic_pr = f"<p:nvPicPr>{c_nv_pr}{c_nv_pic}{nv_pr}</p:nvPicPr>"

    blip_fill = (
        f'<p:blipFill><a:blip r:embed="{poster_rid}"/>{_src_rect_xml(shape)}'
        "<a:stretch><a:fillRect/></a:stretch></p:blipFill>"
    )
    sp_pr = shape_properties_to_xml(shape, design=design, tag="p:spPr")
    return f"<p:pic>{nv_pic_pr}{blip_fill}{sp_pr}</p:pic>"


def diagram_frame_to_xml(
    shape: Shape,
    shape_id: str,
    dm_rid: str,
    lo_rid: str,
    qs_rid: str,
    cs_rid: str,
) -> str:
    """Serialize SmartArt Diagram shape to PresentationML <p:graphicFrame>."""
    c_nv_pr = non_visual_properties_to_xml(shape_id, shape)
    c_nv_gframe = '<p:cNvGraphicFramePr><a:graphicFrameLocks noGrp="1"/></p:cNvGraphicFramePr>'
    nv_pr = placeholder_nv_to_xml(shape)
    nv_graphic_frame = f"<p:nvGraphicFramePr>{c_nv_pr}{c_nv_gframe}{nv_pr}</p:nvGraphicFramePr>"
    xfrm_xml = transform_to_xml(shape, "p:xfrm")
    graphic = (
        "<a:graphic>"
        '<a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/diagram">'
        f'<dgm:relIds xmlns:dgm="http://schemas.openxmlformats.org/drawingml/2006/diagram" '
        f'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
        f'r:dm="{dm_rid}" r:lo="{lo_rid}" r:qs="{qs_rid}" r:cs="{cs_rid}"/>'
        "</a:graphicData>"
        "</a:graphic>"
    )
    return f"<p:graphicFrame>{nv_graphic_frame}{xfrm_xml}{graphic}</p:graphicFrame>"


def shape_to_xml(
    shape: Shape,
    id_resolver: Callable[[str], str],
    design: DesignTemplate | None = None,
    media_resolver: Callable[[str], str] | None = None,
    lang: str = "en-US",
) -> str:
    """Serialize any Shape model into compliant PresentationML XML."""
    # Unedited shape loaded from mc:AlternateContent: write the original block back.
    preserved = render_preserved(shape, id_resolver, media_resolver)
    if preserved is not None:
        return preserved

    objects = OBJECT_FRAMES.get()
    kept_object = objects.to_xml(shape, id_resolver) if objects is not None else None
    if kept_object is not None:
        return kept_object

    def body() -> str:
        xml = _shape_body_to_xml(shape, id_resolver, design, media_resolver, lang)
        return decorate_cnvpr(xml, shape, media_resolver)

    paragraphs = shape.text.paragraphs if shape.text else []
    if not any(r.equation is not None for p in paragraphs for r in p.runs):
        return body()
    # PowerPoint keeps a shape with a formula twice: with the formula, and as plain text
    # for programs that do not know a14.
    token = WRITE_MATH.set(True)
    try:
        with_math = body()
    finally:
        WRITE_MATH.reset(token)
    return (
        f'<mc:AlternateContent xmlns:mc="{NS_MC}"><mc:Choice xmlns:a14="{NS_A14}" Requires="a14">'
        f"{with_math}</mc:Choice><mc:Fallback>{body()}</mc:Fallback></mc:AlternateContent>"
    )


def object_frame_to_xml(
    shape: Shape,
    shape_id: str,
    picture_rid: str,
    object_rid: str,
    design: DesignTemplate | None = None,
) -> str:
    """An embedded or linked file: ``<p:oleObj>`` in a graphic frame, with its picture."""
    ole = shape.ole or {}
    # Pasted on another object, the picture's own properties would name the frame twice.
    face = replace(shape, name="Picture", alt="", link=None, ole=None)
    picture = picture_to_xml(face, "0", picture_rid, design=design)
    how = '<p:link updateAutomatic="1"/>' if ole.get("link") else "<p:embed/>"
    icon = ' showAsIcon="1"' if ole.get("icon") else ""
    label = escape_xml(str(ole.get("label") or ole.get("name") or "Object"))
    size = f'imgW="{pt_to_emu(shape.w)}" imgH="{pt_to_emu(shape.h)}"'
    return (
        f"<p:graphicFrame><p:nvGraphicFramePr>{non_visual_properties_to_xml(shape_id, shape)}"
        '<p:cNvGraphicFramePr><a:graphicFrameLocks noChangeAspect="1"/></p:cNvGraphicFramePr>'
        f"<p:nvPr/></p:nvGraphicFramePr>{transform_to_xml(shape, 'p:xfrm')}"
        f'<a:graphic><a:graphicData uri="{NS_OLE}">'
        f'<p:oleObj name="{label}"{icon} r:id="{object_rid}" {size} '
        f'progId="{escape_xml(str(ole.get("prog_id") or "Package"))}">{how}{picture}</p:oleObj>'
        "</a:graphicData></a:graphic></p:graphicFrame>"
    )


def _shape_body_to_xml(
    shape: Shape,
    id_resolver: Callable[[str], str],
    design: DesignTemplate | None,
    media_resolver: Callable[[str], str] | None,
    lang: str,
) -> str:
    shape_id = id_resolver(shape.id)

    # 0. SmartArt Diagram GraphicFrame
    if (shape.is_diagram or bool(shape.sa)) and media_resolver:
        dm_rid = media_resolver(f"diagram_dm:{shape.id}")
        lo_rid = media_resolver(f"diagram_lo:{shape.id}")
        qs_rid = media_resolver(f"diagram_qs:{shape.id}")
        cs_rid = media_resolver(f"diagram_cs:{shape.id}")
        if dm_rid and lo_rid:
            return diagram_frame_to_xml(shape, shape_id, dm_rid, lo_rid, qs_rid, cs_rid)

    # 1. Group Shapes
    if shape.type == "group":
        c_nv_pr = non_visual_properties_to_xml(shape_id, shape)
        nv_grp_sp_pr = f"<p:nvGrpSpPr>{c_nv_pr}<p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>"
        ch_x, ch_y, ch_w, ch_h = child_space(shape)
        ext_xml = (
            f'<a:chOff x="{pt_to_emu(ch_x)}" y="{pt_to_emu(ch_y)}"/>'
            f'<a:chExt cx="{pt_to_emu(ch_w)}" cy="{pt_to_emu(ch_h)}"/>'
        )
        effects_xml = merged_effects_xml({}, shape.effects)
        grp_sp_pr = (
            f"<p:grpSpPr>{transform_to_xml(shape, 'a:xfrm', ext_xml)}{effects_xml}</p:grpSpPr>"
        )
        with writing_members(shape):
            kids_xml = "".join(
                shape_to_xml(
                    k,
                    id_resolver=id_resolver,
                    design=design,
                    media_resolver=media_resolver,
                    lang=lang,
                )
                for k in shape.kids
            )
        return f"<p:grpSp>{nv_grp_sp_pr}{grp_sp_pr}{kids_xml}</p:grpSp>"

    # 2. Table & Chart Frames
    if shape.is_chart:
        chart_rid = ""
        if media_resolver:
            chart_rid = media_resolver(f"chart:{shape.id}")
        if chart_rid:
            return chart_frame_to_xml(shape, shape_id, chart_rid)

    if shape.type == "table":
        return table_to_xml(shape, shape_id, design=design, lang=lang)

    # 3. Multimedia Video/Audio (true audio/video only; plain images use media_type=="image")
    if shape.media_item and (shape.media_item.is_audio or shape.media_item.is_video):
        poster_rid = ""
        media_rid = ""
        file_rid = ""
        if media_resolver:
            poster_rid = media_resolver(f"media_poster:{shape.id}")
            media_rid = media_resolver(f"media_p14:{shape.id}")
            file_rid = media_resolver(f"media_file:{shape.id}")
        if poster_rid or media_rid:
            return media_picture_to_xml(
                shape,
                shape_id,
                poster_rid=poster_rid or media_rid,
                media_rid=media_rid or poster_rid,
                file_rid=file_rid or media_rid or poster_rid,
                design=design,
            )

    # 4. Pictures / Images
    if shape.type == "image":
        embed_rid = ""
        if media_resolver and shape.media:
            embed_rid = media_resolver(shape.media)
        object_rid = media_resolver(f"{OLE_KEY}{shape.id}") if media_resolver and shape.ole else ""
        if embed_rid and object_rid:
            return object_frame_to_xml(shape, shape_id, embed_rid, object_rid, design)
        if embed_rid:
            return picture_to_xml(shape, shape_id, embed_rid, design=design)

    # 4.1 Connectors (<p:cxnSp>)
    is_named_conn = (
        shape.geom.startswith("straightConnector")
        or "bentConnector" in shape.geom
        or "curvedConnector" in shape.geom
    )
    # A p:cxnSp has no text, so a loaded connector somebody typed into becomes a p:sp.
    was_connector = shape.cxn and (shape.text is None or shape.text.is_empty())
    if was_connector or (
        shape.is_connector and (shape.cxn_start or shape.cxn_end or is_named_conn)
    ):
        c_nv_pr = non_visual_properties_to_xml(shape_id, shape)
        cxn_tags = []
        for tag, end in (("a:stCxn", shape.cxn_start), ("a:endCxn", shape.cxn_end)):
            if end and end.get("id") not in (None, ""):
                # Connection targets are the numeric cNvPr ids of the shapes on this slide.
                num_id = id_resolver(str(end["id"]))
                idx = int(end.get("idx", 0) or 0)
                cxn_tags.append(f'<{tag} id="{num_id}" idx="{idx}"/>')
        c_nv_cxn_pr = f"<p:cNvCxnSpPr>{''.join(cxn_tags)}</p:cNvCxnSpPr>"
        nv_cxn_sp_pr = f"<p:nvCxnSpPr>{c_nv_pr}{c_nv_cxn_pr}<p:nvPr/></p:nvCxnSpPr>"
        sp_pr = shape_properties_to_xml(
            shape, design=design, tag="p:spPr", media_resolver=media_resolver
        )
        # Strict schema order: nvCxnSpPr -> spPr -> style -> extLst
        return f"<p:cxnSp>{nv_cxn_sp_pr}{sp_pr}{_effect_style_xml(shape)}</p:cxnSp>"

    # 4.2 Standard Shapes & Text Boxes
    is_tx_box = shape.type == "text" and not shape.placeholder
    sp_locks = (
        '<p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr>'
        if shape.placeholder
        else '<p:cNvSpPr txBox="1"/>'
        if is_tx_box
        else "<p:cNvSpPr/>"
    )
    c_nv_pr = non_visual_properties_to_xml(shape_id, shape)
    nv_pr = placeholder_nv_to_xml(shape)
    nv_sp_pr = f"<p:nvSpPr>{c_nv_pr}{sp_locks}{nv_pr}</p:nvSpPr>"

    sp_pr = shape_properties_to_xml(
        shape, design=design, tag="p:spPr", media_resolver=media_resolver
    )
    tx_body = (
        text_body_to_xml(
            shape.text, design=design, tag="p:txBody", lang=lang, placeholder=shape.placeholder
        )
        if shape.text
        else ""
    )

    # Strict schema order: nvSpPr -> spPr -> style -> txBody -> extLst
    return f"<p:sp>{nv_sp_pr}{sp_pr}{_effect_style_xml(shape)}{tx_body}</p:sp>"
