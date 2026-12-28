# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Slide and speaker notes XML serialization for PresentationML."""

from __future__ import annotations

import re
from collections.abc import Callable

from atboffice.modules.presentation.io.source_controls import ControlWriter
from atboffice.modules.presentation.io.source_objects import OBJECT_FRAMES, ObjectFrameWriter
from atboffice.modules.presentation.io.writer_shapes import shape_to_xml
from atboffice.modules.presentation.io.writer_text import FOLLOW_THEME_FONTS, LINK_RESOLVER
from atboffice.modules.presentation.io.writer_timing import timing_to_xml
from atboffice.modules.presentation.io.writer_transition import transition_to_xml
from atboffice.modules.presentation.io.xml_utils import (
    NS_A,
    NS_P,
    NS_R,
    XML_DECL,
    escape_xml,
    fill_to_xml,
    hf_ext_to_xml,
)
from atboffice.modules.presentation.models.designs import DesignTemplate
from atboffice.modules.presentation.models.slide import Slide
from atboffice.vfs import etree as ET
from atboffice.vfs.order import enforce_schema_order

#: The id of every ``<p:sp>``: the shapes a build list may name.
_SP_ID = re.compile(r'<p:sp\b[^>]*>\s*<p:nvSpPr\b[^>]*>\s*<p:cNvPr\b[^>]*?\sid="(\d+)"')


def slide_bg_to_xml(
    slide: Slide,
    design: DesignTemplate | None,
    media_resolver: Callable[[str], str] | None,
) -> str:
    """``<p:bg>`` for a slide that has its own background (not one inherited on load)."""
    bg = slide.bg
    if bg is None or bg.to_dict() == getattr(slide, "_inherited_bg", None):
        return ""
    embed = ""
    if bg.type == "img":
        if not (bg.image_path and media_resolver):
            return ""
        embed = media_resolver(bg.image_path)
        if not embed:
            return ""
    return f"<p:bg><p:bgPr>{fill_to_xml(bg, design, embed or None)}<a:effectLst/></p:bgPr></p:bg>"


#: ``a:overrideClrMapping`` needs all twelve attributes; these stand in for missing ones.
_CLR_MAP_DEFAULTS = {
    "bg1": "lt1",
    "tx1": "dk1",
    "bg2": "lt2",
    "tx2": "dk2",
    **{slot: slot for slot in (*(f"accent{n}" for n in range(1, 7)), "hlink", "folHlink")},
}
_CLR_MAP_SLOTS = frozenset(_CLR_MAP_DEFAULTS.values())


def clr_map_ovr_to_xml(slide: Slide, design: DesignTemplate | None, keeps_layout: bool) -> str:
    """``<p:clrMapOvr>``: the slide's own colour mapping, or the master's when it has none.

    A mapping the slide only took from its layout on load stays with the layout while the
    slide is still on it (``keeps_layout``).
    """
    own = slide.clr_map_ovr
    if not own or (keeps_layout and own == getattr(slide, "_inherited_clr_map_ovr", None)):
        return "<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr>"
    base = {**_CLR_MAP_DEFAULTS, **(design.clr_map if design is not None else {})}
    attrs = []
    for name, default in _CLR_MAP_DEFAULTS.items():
        slot = next((s for s in (own.get(name), base[name]) if s in _CLR_MAP_SLOTS), default)
        attrs.append(f'{name}="{slot}"')
    return f"<p:clrMapOvr><a:overrideClrMapping {' '.join(attrs)}/></p:clrMapOvr>"


def slide_to_xml(
    slide: Slide,
    design: DesignTemplate | None = None,
    media_resolver: Callable[[str], str] | None = None,
    lang: str = "en-US",
    controls: ControlWriter | None = None,
    objects: ObjectFrameWriter | None = None,
    follow_theme_fonts: bool = False,
) -> str:
    """Serialize Slide model into a complete PresentationML <p:sld> XML document.

    ``follow_theme_fonts`` leaves out the fonts and the colour mapping inherited on load; it
    needs the slide to keep the layout it was loaded with.
    """
    next_id_val = 2
    resolved_ids: dict[str, str] = {}

    def id_resolver(sid: str) -> str:
        nonlocal next_id_val
        if sid in resolved_ids:
            return resolved_ids[sid]
        val = str(next_id_val)
        next_id_val += 1
        resolved_ids[sid] = val
        return val

    # Root group non-visual container
    grp_root = (
        "<p:nvGrpSpPr>"
        '<p:cNvPr id="1" name=""/>'
        "<p:cNvGrpSpPr/>"
        "<p:nvPr/>"
        "</p:nvGrpSpPr>"
        "<p:grpSpPr>"
        "<a:xfrm>"
        '<a:off x="0" y="0"/><a:ext cx="0" cy="0"/>'
        '<a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/>'
        "</a:xfrm>"
        "</p:grpSpPr>"
    )

    token = LINK_RESOLVER.set(media_resolver)
    objects_token = OBJECT_FRAMES.set(objects)
    fonts_token = FOLLOW_THEME_FONTS.set(follow_theme_fonts)
    try:
        shapes_xml = "".join(
            shape_to_xml(
                sh,
                id_resolver=id_resolver,
                design=design,
                media_resolver=media_resolver,
                lang=lang,
            )
            for sh in slide.shapes
            if controls is None or not controls.keeps(sh)
        )
    finally:
        FOLLOW_THEME_FONTS.reset(fonts_token)
        OBJECT_FRAMES.reset(objects_token)
        LINK_RESOLVER.reset(token)

    sp_tree = f"<p:spTree>{grp_root}{shapes_xml}</p:spTree>"
    controls_xml = controls.to_xml(id_resolver) if controls is not None else ""
    c_sld = (
        f"<p:cSld>{slide_bg_to_xml(slide, design, media_resolver)}{sp_tree}{controls_xml}</p:cSld>"
    )
    clr_map = clr_map_ovr_to_xml(slide, design, keeps_layout=follow_theme_fonts)
    trans_xml = transition_to_xml(slide.transition, media_resolver)
    timing_xml = timing_to_xml(slide, resolved_ids, frozenset(_SP_ID.findall(shapes_xml)))
    hf_ext = hf_ext_to_xml(getattr(slide, "hf", None))

    attrs = [
        f'xmlns:a="{NS_A}"',
        f'xmlns:r="{NS_R}"',
        f'xmlns:p="{NS_P}"',
    ]
    if slide.hidden:
        attrs.append('show="0"')
    if slide.hide_master:
        attrs.append('showMasterSp="0"')

    raw_xml = f"<p:sld {' '.join(attrs)}>{c_sld}{clr_map}{trans_xml}{timing_xml}{hf_ext}</p:sld>"
    elem = ET.fromstring(raw_xml)
    enforce_schema_order(elem, "slide")

    xml_body = ET.tostring(elem, encoding="unicode")
    xml_body = _declare_required_prefixes(xml_body, slide.shapes)
    return f"{XML_DECL}{xml_body}"


def _declare_required_prefixes(xml_body: str, shapes: list) -> str:
    """Declare mc:Choice ``Requires`` prefixes that ElementTree dropped as unused."""
    head_end = xml_body.find(">")
    if head_end < 0:
        return xml_body
    head = xml_body[:head_end]
    extra: dict[str, str] = {}
    for sh in shapes:
        src = getattr(sh, "alt_content", None)
        for prefix, uri in (src.namespaces if src else {}).items():
            if f'xmlns:{prefix}="' not in head:
                extra.setdefault(prefix, uri)
    if not extra:
        return xml_body
    decls = "".join(f' xmlns:{p}="{escape_xml(u)}"' for p, u in extra.items())
    return head + decls + xml_body[head_end:]


def notes_slide_to_xml(
    notes_text: str,
    lang: str = "en-US",
) -> str:
    """Serialize speaker notes into a PresentationML <p:notes> document."""
    lines = notes_text.split("\n")
    paras: list[str] = []
    for line in lines:
        if line:
            r_pr = f'<a:rPr lang="{lang}" dirty="0"/>'
            t_xml = f"<a:t>{escape_xml(line)}</a:t>"
            paras.append(f"<a:p><a:r>{r_pr}{t_xml}</a:r></a:p>")
        else:
            paras.append(f'<a:p><a:endParaRPr lang="{lang}" dirty="0"/></a:p>')

    paras_xml = "".join(paras) or f'<a:p><a:endParaRPr lang="{lang}"/></a:p>'

    grp_root = (
        "<p:nvGrpSpPr>"
        '<p:cNvPr id="1" name=""/>'
        "<p:cNvGrpSpPr/>"
        "<p:nvPr/>"
        "</p:nvGrpSpPr>"
        "<p:grpSpPr>"
        "<a:xfrm>"
        '<a:off x="0" y="0"/><a:ext cx="0" cy="0"/>'
        '<a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/>'
        "</a:xfrm>"
        "</p:grpSpPr>"
    )

    sld_img_sp = (
        "<p:sp>"
        "<p:nvSpPr>"
        '<p:cNvPr id="2" name="Slide Image Placeholder 1"/>'
        '<p:cNvSpPr><a:spLocks noGrp="1" noRot="1" noChangeAspect="1"/></p:cNvSpPr>'
        '<p:nvPr><p:ph type="sldImg"/></p:nvPr>'
        "</p:nvSpPr>"
        "<p:spPr/>"
        "</p:sp>"
    )
    notes_sp = (
        "<p:sp>"
        "<p:nvSpPr>"
        '<p:cNvPr id="3" name="Notes Placeholder 2"/>'
        '<p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr>'
        '<p:nvPr><p:ph type="body" idx="1"/></p:nvPr>'
        "</p:nvSpPr>"
        "<p:spPr/>"
        f"<p:txBody><a:bodyPr/><a:lstStyle/>{paras_xml}</p:txBody>"
        "</p:sp>"
    )

    sp_tree = f"<p:spTree>{grp_root}{sld_img_sp}{notes_sp}</p:spTree>"
    c_sld = f"<p:cSld>{sp_tree}</p:cSld>"
    clr_map = "<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr>"

    root_xml = (
        f'<p:notes xmlns:a="{NS_A}" xmlns:r="{NS_R}" xmlns:p="{NS_P}">{c_sld}{clr_map}</p:notes>'
    )
    return f"{XML_DECL}{root_xml}"
