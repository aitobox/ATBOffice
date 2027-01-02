# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Text and Typography XML serialization for PresentationML."""

from __future__ import annotations

import re
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import replace
from typing import Any

from atboffice.drawing.effect_list import merged_effects_xml
from atboffice.modules.presentation.io.picture_bullets import picture_bullet_to_xml
from atboffice.modules.presentation.io.pptx_links import SHOW_JUMPS, hlinks_xml
from atboffice.modules.presentation.io.source_bullets import keeps_text_color, kept_bullet
from atboffice.modules.presentation.io.source_text import kept_source_text
from atboffice.modules.presentation.io.text_picture_fill import text_picture_to_xml
from atboffice.modules.presentation.io.xml_utils import (
    NS_A,
    NS_R,
    color_to_xml,
    escape_xml,
    pt_to_emu,
    shadow_to_xml,
)
from atboffice.modules.presentation.models.designs import DesignTemplate
from atboffice.modules.presentation.models.shape import PlaceholderInfo
from atboffice.modules.presentation.models.text import (
    OUTLINE_CHOICES,
    BulletInfo,
    Paragraph,
    TabStop,
    TextBody,
    TextRun,
    inherited_size_source,
)
from atboffice.modules.writer.models.omml import NS_M, serialize_omml
from atboffice.vfs import etree as ET

# Set by ``slide_to_xml`` while a slide is serialized: resolves ``hlink:``/``sldjump:`` and
# media keys into relationship ids, so run hyperlinks and picture fills can be written.
LINK_RESOLVER: ContextVar[Callable[[str], str] | None] = ContextVar(
    "pptx_link_resolver", default=None
)
# On while a slide still on the layout it was loaded with is saved: runs leave out the font
# they inherited from it (TextRun.font_inherited).
FOLLOW_THEME_FONTS: ContextVar[bool] = ContextVar("pptx_follow_theme_fonts", default=False)
# Whose styles the paragraph being written has (inherited_size_source), or "*" in WordArt text.
# Runs leave out a size they inherited from the same ones (TextRun.size_inherited).
SIZE_SOURCE: ContextVar[str | None] = ContextVar("pptx_size_source", default=None)
# On while the ``mc:Choice`` branch of a shape with formulas is written.
WRITE_MATH: ContextVar[bool] = ContextVar("pptx_write_math", default=False)


def _run_link(link: str) -> dict[str, Any]:
    """Text-run link (a URL, slide part or ``ppaction://`` jump) as a ``Shape.link`` dict."""
    if link.startswith("ppaction://hlinkshowjump"):
        jump = link.split("jump=", 1)[-1]
        action = next((k for k, v in SHOW_JUMPS.items() if v == jump), None)
        return {"actions": {"click": {"action": action}}} if action else {}
    m = re.match(r"^(?:\.\./slides/)?(slide\d+\.xml)$", link)
    if m:
        return {"actions": {"click": {"action": "slide", "slide": f"part:{m.group(1)}"}}}
    return {"url": link, "kind": "external"}


def _follows_inherited_size(run: TextRun | dict[str, Any]) -> bool:
    if not isinstance(run, TextRun) or run.size != run.size_inherited:
        return False
    source = SIZE_SOURCE.get()
    # WordArt text with a size would no longer fill its shape (#1119).
    return source == "*" or (
        FOLLOW_THEME_FONTS.get() and source is not None and source == run.size_source
    )


def _outline_to_xml(outline: dict[str, Any], design: DesignTemplate | None) -> str:
    """``a:ln`` of a run outline (``TextRun.outline``)."""
    said = {key: outline.get(key) for key in OUTLINE_CHOICES}
    cap, dash, join = (v if v in OUTLINE_CHOICES[k] else None for k, v in said.items())
    width = int(round(max(0.0, float(outline.get("w", 0.75) or 0.0)) * 12700))
    if outline.get("none"):
        body = "<a:noFill/>"
    else:
        color = color_to_xml(str(outline["color"]), outline.get("alpha"), design)
        body = f"<a:solidFill>{color}</a:solidFill>"
    if dash:
        body += f'<a:prstDash val="{dash}"/>'
    if join:
        limit = escape_xml(str(outline.get("lim", "800000"))) if join == "miter" else ""
        body += f'<a:{join} lim="{limit}"/>' if limit else f"<a:{join}/>"
    cap_attr = f' cap="{cap}"' if cap else ""
    return f'<a:ln w="{width}"{cap_attr}>{body}</a:ln>'


def run_props_to_xml(
    run: TextRun | dict[str, Any],
    tag: str = "a:rPr",
    design: DesignTemplate | None = None,
    lang: str = "en-US",
) -> str:
    """Generate run properties XML element (<a:rPr>, <a:endParaRPr>, etc.)."""
    run_lang = run.lang if isinstance(run, TextRun) else run.get("lang")
    if isinstance(run_lang, str) and re.fullmatch(r"[A-Za-z]{2,8}(-[A-Za-z0-9]{1,8})*", run_lang):
        lang = run_lang
    attrs: list[str] = [f'lang="{lang}"', 'dirty="0"']

    sz = run.size if isinstance(run, TextRun) else run.get("sz")
    if sz and not _follows_inherited_size(run):
        attrs.append(f'sz="{int(round(float(sz) * 100))}"')

    bold = run.bold if isinstance(run, TextRun) else run.get("b", False)
    if bold:
        attrs.append('b="1"')
    elif run.bold_off if isinstance(run, TextRun) else run.get("bOff"):
        attrs.append('b="0"')

    italic = run.italic if isinstance(run, TextRun) else run.get("i", False)
    if italic:
        attrs.append('i="1"')

    underline = run.underline if isinstance(run, TextRun) else run.get("u", False)
    u_style = (run.u_style if isinstance(run, TextRun) else run.get("uStyle")) or "sng"
    u_cmpd = (run.u_cmpd if isinstance(run, TextRun) else run.get("uCmpd")) or ""
    if underline:
        attrs.append(f'u="{escape_xml(str(u_style))}"')

    strike = run.strike if isinstance(run, TextRun) else run.get("strike", False)
    if strike:
        attrs.append('strike="sngStrike"')

    cap = run.cap if isinstance(run, TextRun) else run.get("cap")
    if cap in ("all", "small", "none"):
        attrs.append(f'cap="{cap}"')

    spc = run.spc if isinstance(run, TextRun) else run.get("spc")
    if spc is not None:
        attrs.append(f'spc="{int(round(float(spc) * 100))}"')

    baseline = run.baseline if isinstance(run, TextRun) else run.get("base", 0)
    if baseline:
        attrs.append(f'baseline="{int(round(float(baseline)))}"')

    inner_xml = ""
    color = run.color if isinstance(run, TextRun) else run.get("color")
    grad = run.grad if isinstance(run, TextRun) else run.get("grad")
    resolver = LINK_RESOLVER.get()
    pic = (grad or {}).get("pic")
    pic_rid = resolver(pic["media"]) if pic and resolver is not None else ""
    if pic_rid:
        inner_xml += text_picture_to_xml(pic, pic_rid)
    elif grad and grad.get("xml"):
        inner_xml += str(grad["xml"])
    elif grad and grad.get("stops"):
        gs = "".join(
            f'<a:gs pos="{int(round(max(0.0, min(1.0, float(p))) * 100000))}">'
            f"{color_to_xml(str(c), design=design)}</a:gs>"
            for p, c in grad["stops"]
        )
        ang = int(round(float(grad.get("ang", 0.0) or 0.0) * 60000)) % 21600000
        inner_xml += (
            f'<a:gradFill><a:gsLst>{gs}</a:gsLst><a:lin ang="{ang}" scaled="0"/></a:gradFill>'
        )
    elif color:
        alpha = run.alpha if isinstance(run, TextRun) else run.get("a")
        c_xml = color_to_xml(color, alpha, design)
        inner_xml += f"<a:solidFill>{c_xml}</a:solidFill>"

    outline = run.outline if isinstance(run, TextRun) else run.get("ln")
    if isinstance(outline, dict) and (outline.get("color") or outline.get("none")):
        # CT_TextCharacterProperties puts a:ln before the fill.
        inner_xml = _outline_to_xml(outline, design) + inner_xml

    shadow = run.shadow if isinstance(run, TextRun) else bool(run.get("shd", run.get("shadow")))
    shadow_fx = run.shadow_fx if isinstance(run, TextRun) else None
    effects = run.effects if isinstance(run, TextRun) else run.get("fx")
    if shadow and shadow_fx is None:
        plain_shadow = (
            '<a:outerShdw blurRad="38100" dist="38100" dir="2700000" algn="tl">'
            '<a:srgbClr val="000000"><a:alpha val="40000"/></a:srgbClr></a:outerShdw>'
        )
        inner_xml += merged_effects_xml({"outerShdw": plain_shadow}, effects)
    else:
        inner_xml += shadow_to_xml(shadow_fx if shadow else None, design, kept=effects)

    if underline and u_cmpd:
        # CT_TextCharacterProperties puts uLn after the fills and effects, before latin.
        inner_xml += f'<a:uLn cmpd="{escape_xml(str(u_cmpd))}"/>'

    font = run.font if isinstance(run, TextRun) else run.get("font")
    if FOLLOW_THEME_FONTS.get() and isinstance(run, TextRun) and font == run.font_inherited:
        font = None
    if font:
        inner_xml += f'<a:latin typeface="{escape_xml(font)}"/>'

    font_ea = run.font_ea if isinstance(run, TextRun) else run.get("fontEA")
    if font_ea:
        inner_xml += f'<a:ea typeface="{escape_xml(font_ea)}"/>'
    # What the file says for complex scripts stays with the font it said it for.
    as_loaded = isinstance(run, TextRun) and bool(font) and font == run.cs_latin
    font_cs = run.font_cs if isinstance(run, TextRun) and as_loaded else font
    if font_cs:
        inner_xml += f'<a:cs typeface="{escape_xml(font_cs)}"/>'

    link = run.link if isinstance(run, TextRun) else run.get("link")
    if link and resolver is not None and tag == "a:rPr":
        inner_xml += hlinks_xml(_run_link(str(link)), resolver)

    attr_str = f" {' '.join(attrs)}" if attrs else ""
    if inner_xml:
        return f"<{tag}{attr_str}>{inner_xml}</{tag}>"
    return f"<{tag}{attr_str}/>"


def bullet_to_xml(
    bullet: BulletInfo | dict[str, Any] | None,
    design: DesignTemplate | None = None,
) -> str:
    """Generate bullet formatting XML for paragraph properties."""
    if not bullet:
        return ""
    b_type = bullet.type if isinstance(bullet, BulletInfo) else bullet.get("t", "none")
    b_char = bullet.char if isinstance(bullet, BulletInfo) else bullet.get("ch", "•")
    b_clr = bullet.color if isinstance(bullet, BulletInfo) else bullet.get("c")

    xml = ""
    if b_clr:
        c_elem = color_to_xml(b_clr, design=design)
        xml += f"<a:buClr>{c_elem}</a:buClr>"

    if b_type == "none":
        return xml + "<a:buNone/>"
    b_src = bullet.src if isinstance(bullet, BulletInfo) else bullet.get("src")
    if not b_clr and keeps_text_color(b_src, b_type, b_char):
        xml += "<a:buClrTx/>"
    kept = kept_bullet(b_src, b_type, b_char)
    if b_type == "blip":
        pic = bullet.pic if isinstance(bullet, BulletInfo) else bullet.get("pic")
        return xml + picture_bullet_to_xml(pic, LINK_RESOLVER.get(), kept[0] if kept else "")
    if b_type == "char" and kept is not None:
        font_xml, raw_char = kept
        return xml + f'{font_xml}<a:buChar char="{escape_xml(raw_char)}"/>'
    if b_type == "char":
        return xml + f'<a:buFont typeface="Arial"/><a:buChar char="{escape_xml(b_char)}"/>'
    if b_type in ("auto", "num"):
        if isinstance(bullet, BulletInfo):
            scheme = bullet.scheme or "arabicPeriod"
            start = int(bullet.start or 1)
        else:
            scheme = bullet.get("scheme") or "arabicPeriod"
            try:
                start = int(bullet.get("start", 1) or 1)
            except (TypeError, ValueError):
                start = 1
        if kept is not None:
            xml += kept[0]
        start_attr = f' startAt="{start}"' if start != 1 else ""
        return xml + f'<a:buAutoNum type="{escape_xml(scheme)}"{start_attr}/>'
    return xml


def _spc_to_xml(spc_val: dict[str, Any] | None, tag: str) -> str:
    """Serialize spacing specification to DrawingML XML element."""
    if not spc_val or not isinstance(spc_val, dict):
        return ""
    if "pts" in spc_val and spc_val["pts"] is not None:
        pts_val = int(round(float(spc_val["pts"]) * 100.0))
        return f'<{tag}><a:spcPts val="{pts_val}"/></{tag}>'
    if "pct" in spc_val and spc_val["pct"] is not None:
        pct_val = int(round(float(spc_val["pct"]) * 1000.0))
        return f'<{tag}><a:spcPct val="{pct_val}"/></{tag}>'
    return ""


def math_to_xml(run: TextRun, design: DesignTemplate | None = None) -> str:
    """A run's formula as ``<a14:m>``; a14 is declared by the ``mc:Choice`` around it."""
    root = serialize_omml(run.math)
    for node in root.iter(f"{{{NS_M}}}r"):
        if any(ET.QName(child).localname == "rPr" and child.prefix == "a" for child in node):
            continue
        look = replace(run, underline=False, link=None, field=None, font="Cambria Math")
        props = run_props_to_xml(look, tag="a:rPr", design=design)
        wrapper = ET.fromstring(f'<x xmlns:a="{NS_A}" xmlns:r="{NS_R}">{props}</x>')
        text = node.find(f"{{{NS_M}}}t")
        node.insert(list(node).index(text) if text is not None else 0, wrapper[0])
    return f"<a14:m>{ET.tostring(root, encoding='unicode')}</a14:m>"


def tab_list_to_xml(stops: list[TabStop]) -> str:
    """``a:tabLst``; an empty one keeps inherited tab stops from applying."""
    tabs = "".join(f'<a:tab pos="{pt_to_emu(s.pos_pt)}" algn="{s.algn}"/>' for s in stops)
    return f"<a:tabLst>{tabs}</a:tabLst>"


def paragraph_to_xml(
    para: Paragraph,
    design: DesignTemplate | None = None,
    lang: str = "en-US",
) -> str:
    """Generate paragraph XML (<a:p>) with runs and end-run properties."""
    p_attrs: list[str] = []
    if para.level > 0:
        p_attrs.append(f'lvl="{para.level}"')

    props = para.props or {}
    algn = props.get("algn", "l")
    if algn and algn != "l":
        p_attrs.append(f'algn="{algn}"')
    if para.rtl is not None:
        p_attrs.append(f'rtl="{int(para.rtl)}"')
    if "marL" in props:
        p_attrs.append(f'marL="{pt_to_emu(props["marL"])}"')
    if "indent" in props:
        p_attrs.append(f'indent="{pt_to_emu(props["indent"])}"')
    if "defTabSz" in props:
        p_attrs.append(f'defTabSz="{pt_to_emu(props["defTabSz"])}"')

    p_attr_str = f" {' '.join(p_attrs)}" if p_attrs else ""
    bu_xml = bullet_to_xml(props.get("bu"), design=design)

    kids = ""
    if "lnSpc" in props:
        kids += _spc_to_xml(props["lnSpc"], "a:lnSpc")
    if "spcBef" in props:
        kids += _spc_to_xml(props["spcBef"], "a:spcBef")
    if "spcAft" in props:
        kids += _spc_to_xml(props["spcAft"], "a:spcAft")
    if bu_xml:
        kids += bu_xml
    if "tabLst" in props:
        kids += tab_list_to_xml(para.tab_stops)

    p_pr_xml = ""
    if p_attr_str or kids:
        p_pr_xml = f"<a:pPr{p_attr_str}>{kids}</a:pPr>"

    runs_xml: list[str] = []
    for r in para.runs:
        if WRITE_MATH.get() and r.equation is not None:
            runs_xml.append(math_to_xml(r, design))
            continue
        if r.field:
            fld_id = "{8B94F3C4-F6DF-4E38-A3BA-50E06A911CD2}"
            fld_type = escape_xml(r.field)
            r_pr = run_props_to_xml(r, tag="a:rPr", design=design, lang=lang)
            runs_xml.append(
                f'<a:fld id="{fld_id}" type="{fld_type}">'
                f"{r_pr}<a:t>{escape_xml(r.text)}</a:t></a:fld>"
            )
            continue

        parts = r.text.split("\n")
        for i, part in enumerate(parts):
            if i > 0:
                r_pr = run_props_to_xml(r, tag="a:rPr", design=design, lang=lang)
                runs_xml.append(f"<a:br>{r_pr}</a:br>")
            if part:
                r_pr = run_props_to_xml(r, tag="a:rPr", design=design, lang=lang)
                runs_xml.append(f"<a:r>{r_pr}<a:t>{escape_xml(part)}</a:t></a:r>")

    if runs_xml and para.end_props.get("absent"):
        return f"<a:p>{p_pr_xml}{''.join(runs_xml)}</a:p>"
    end: TextRun | dict[str, Any] = para.end_props
    if para.runs and set(para.end_props) <= {"fx"}:
        # Only its effects are its own; the rest is as in the last run.
        end = para.runs[-1]
        if para.end_props:
            end = replace(end, effects=para.end_props["fx"])
    end_r_pr = run_props_to_xml(
        end,
        tag="a:endParaRPr",
        design=design,
        lang=lang,
    )
    content_xml = "".join(runs_xml) + end_r_pr
    return f"<a:p>{p_pr_xml}{content_xml}</a:p>"


def body_properties_to_xml(text_body: TextBody) -> str:
    """Generate text body properties XML (<a:bodyPr>)."""
    ins = text_body.insets
    l_ins = pt_to_emu(ins[0], default=91440)
    t_ins = pt_to_emu(ins[1], default=45720)
    r_ins = pt_to_emu(ins[2], default=91440)
    b_ins = pt_to_emu(ins[3], default=45720)

    wrap_str = "square" if text_body.wrap else "none"
    anchor_str = text_body.anchor or "t"

    attrs = []
    if text_body.body_rot is not None:
        attrs.append(f'rot="{int(round(text_body.body_rot * 60000))}"')
    attrs += [
        f'wrap="{wrap_str}"',
        f'lIns="{l_ins}"',
        f'tIns="{t_ins}"',
        f'rIns="{r_ins}"',
        f'bIns="{b_ins}"',
        f'anchor="{anchor_str}"',
    ]
    if getattr(text_body, "anchor_ctr", False):
        attrs.append('anchorCtr="1"')
    cols = getattr(text_body, "cols", getattr(text_body, "columns", 1))
    if cols > 1:
        attrs.append(f'numCol="{cols}"')
        attrs.append(f'spcCol="{pt_to_emu(getattr(text_body, "col_gap", 0.0))}"')
    elif getattr(text_body, "has_explicit_cols", False):
        attrs.append('numCol="1"')  # keeps a multi-column layout from applying
    rtl_col = "1" if getattr(text_body, "rtl_col", False) else "0"
    attrs.append(f'rtlCol="{rtl_col}"')
    if getattr(text_body, "from_wordart", False):
        attrs.append('fromWordArt="1"')
    vert = getattr(text_body, "vert", None)
    if vert:
        attrs.append(f'vert="{escape_xml(str(vert))}"')

    if text_body.upright is not None:
        attrs.append(f'upright="{int(text_body.upright)}"')

    inner = ""
    warp = getattr(text_body, "warp", None)
    if warp:
        gds = "".join(
            f'<a:gd name="{escape_xml(str(k))}" fmla="val {int(round(v))}"/>'
            for k, v in (getattr(text_body, "warp_adj", None) or {}).items()
        )
        inner += (
            f'<a:prstTxWarp prst="{escape_xml(str(warp))}"><a:avLst>{gds}</a:avLst></a:prstTxWarp>'
        )
    elif text_body.says_no_warp:
        inner += '<a:prstTxWarp prst="textNoShape"><a:avLst/></a:prstTxWarp>'
    if text_body.autofit == "shape":
        inner += "<a:spAutoFit/>"
    elif text_body.autofit == "norm":
        na_attrs: list[str] = []
        if abs(getattr(text_body, "font_scale", 1.0) - 1.0) > 0.001:
            na_attrs.append(f'fontScale="{int(round(text_body.font_scale * 100000))}"')
        if getattr(text_body, "ln_spc_reduction", 0.0) > 0.001:
            na_attrs.append(f'lnSpcReduction="{int(round(text_body.ln_spc_reduction * 100000))}"')
        attrs_str = f" {' '.join(na_attrs)}" if na_attrs else ""
        inner += f"<a:normAutofit{attrs_str}/>"
    elif text_body.no_autofit:
        inner += "<a:noAutofit/>"
    inner += (text_body.scene3d or {}).get("xml", "")

    return f"<a:bodyPr {' '.join(attrs)}>{inner}</a:bodyPr>"


def text_body_to_xml(
    text_body: TextBody | None,
    design: DesignTemplate | None = None,
    tag: str = "p:txBody",
    lang: str = "en-US",
    placeholder: PlaceholderInfo | None = None,
) -> str:
    """Serialize complete TextBody model to XML element (<p:txBody>).

    ``placeholder`` is that of the shape, whose styles the text inherits.
    """
    if not text_body:
        return ""
    if (kept := kept_source_text(text_body, tag)) is not None:
        return kept
    body_pr = body_properties_to_xml(text_body)
    lst_style = "<a:lstStyle/>"
    paras: list[str] = []
    for p in text_body.paragraphs or [Paragraph()]:
        source = "*" if text_body.from_wordart else inherited_size_source(placeholder, p.level)
        token = SIZE_SOURCE.set(source)
        try:
            paras.append(paragraph_to_xml(p, design=design, lang=lang))
        finally:
            SIZE_SOURCE.reset(token)
    return f"<{tag}>{body_pr}{lst_style}{''.join(paras)}</{tag}>"
