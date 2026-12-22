# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Slide and speaker notes XML serialization for PresentationML."""

from __future__ import annotations

import logging
from collections.abc import Callable

from atboffice.modules.presentation.io.writer_shapes import shape_to_xml
from atboffice.modules.presentation.io.writer_text import LINK_RESOLVER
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
from atboffice.modules.presentation.models.slide import Animation, Slide, Transition
from atboffice.vfs import etree as ET
from atboffice.vfs.order import enforce_schema_order

logger = logging.getLogger(__name__)

ENTR_TO_PID = {
    "appear": 1,
    "flyIn": 2,
    "blinds": 3,
    "box": 4,
    "checkerboard": 5,
    "circle": 6,
    "diamond": 8,
    "dissolve": 9,
    "fade": 10,
    "peekIn": 12,
    "plus": 13,
    "randomBars": 14,
    "split": 16,
    "strips": 18,
    "wedge": 20,
    "wheel": 21,
    "wipe": 22,
    "zoom": 23,
    "ascend": 42,
    "descend": 47,
    "spinner": 49,
    "expand": 55,
}

EXIT_TO_PID = {
    "disappear": 1,
    "flyOut": 2,
    "descend": 47,
    "fade": 10,
    "zoom": 23,
}

EMPH_TO_PID = {
    "growShrink": 6,
    "spin": 8,
    "transparency": 9,
    "teeter": 32,
    "blink": 35,
}

DIR_TO_SUB = {
    "b": 1,
    "l": 2,
    "r": 4,
    "t": 8,
    "rb": 5,
    "rt": 9,
    "lb": 6,
    "lt": 10,
}


def transition_to_xml(trans: Transition | None) -> str:
    """Generate transition element (<p:transition>)."""
    if not trans or (
        trans.type == "none" and trans.click and trans.after is None and not trans.sound
    ):
        return ""

    attrs: list[str] = [f'spd="{trans.speed or "fast"}"']
    if not trans.click:
        attrs.append('advClick="0"')
    if trans.after is not None:
        attrs.append(f'advTm="{int(round(trans.after * 1000))}"')

    t_type = trans.type
    child = ""
    if t_type in ("fade", "circle", "diamond", "dissolve", "newsflash", "plus", "wedge"):
        child = f"<p:{t_type}/>"
    elif t_type in ("wipe", "push", "cover", "pull"):
        d = trans.dir or "l"
        child = f'<p:{t_type} dir="{d}"/>'
    elif t_type in ("blinds", "checker", "randomBar", "comb"):
        d = trans.dir or "horz"
        child = f'<p:{t_type} dir="{d}"/>'
    elif t_type == "split":
        o = trans.orient or "horz"
        d = trans.dir or "out"
        child = f'<p:split orient="{o}" dir="{d}"/>'
    elif t_type == "wheel":
        spokes = trans.spokes or 4
        child = f'<p:wheel spokes="{spokes}"/>'
    elif t_type == "zoom":
        d = trans.dir or "in"
        child = f'<p:zoom dir="{d}"/>'
    elif t_type == "cut":
        thru = ' thruBlk="1"' if trans.thruBlk else ""
        child = f"<p:cut{thru}/>"
    elif t_type == "strips":
        d = trans.dir or "ld"
        child = f'<p:strips dir="{d}"/>'
    elif t_type == "random":
        child = "<p:random/>"
    elif t_type != "none":
        child = f"<p:{t_type}/>"

    sound_xml = ""
    if getattr(trans, "sound", ""):
        from xml.sax.saxutils import quoteattr

        sound_xml = (
            f"<p:sndAc><p:stSnd><p:snd name={quoteattr(str(trans.sound))}/></p:stSnd></p:sndAc>"
        )

    return f"<p:transition {' '.join(attrs)}>{child}{sound_xml}</p:transition>"


def _motion_path(pts: list[list[float]]) -> str:
    """DrawingML motion path (``M x y L x y ... E``) relative to the shape position."""
    if not pts:
        return "M 0 0 L 0.25 0 E"
    first, *rest = pts
    segs = [f"M {first[0]:g} {first[1]:g}"] + [f"L {p[0]:g} {p[1]:g}" for p in rest]
    return " ".join(segs) + " E"


def _animation_behaviors(a: Animation, tgt: str, dur: int, next_id: int) -> tuple[str, int]:
    """Behaviour list (``p:set``/``p:animEffect``/``p:animMotion``...) for one effect."""

    def bhvr(attr: str | None, d: int) -> str:
        nonlocal next_id
        cid = next_id
        next_id += 1
        names = f"<p:attrNameLst><p:attrName>{attr}</p:attrName></p:attrNameLst>" if attr else ""
        return (
            f'<p:cBhvr><p:cTn id="{cid}" dur="{d}" fill="hold">'
            '<p:stCondLst><p:cond delay="0"/></p:stCondLst></p:cTn>'
            f"{tgt}{names}</p:cBhvr>"
        )

    def visibility(val: str) -> str:
        return f'<p:set>{bhvr("style.visibility", 1)}<p:to><p:strVal val="{val}"/></p:to></p:set>'

    if a.cls == "entr":
        xml = visibility("visible")
        if a.eff not in ("appear",):
            xml += f'<p:animEffect transition="in" filter="fade">{bhvr(None, dur)}</p:animEffect>'
    elif a.cls == "exit":
        xml = ""
        if a.eff not in ("appear", "disappear"):
            xml += f'<p:animEffect transition="out" filter="fade">{bhvr(None, dur)}</p:animEffect>'
        xml += visibility("hidden")
    elif a.cls == "path":
        xml = (
            f'<p:animMotion origin="layout" path="{_motion_path(a.pts)}" '
            f'pathEditMode="relative">{bhvr("ppt_x", dur)}</p:animMotion>'
        )
    elif a.eff == "spin":
        by = int(round(float(a.amount or 360) * 60000))
        xml = f'<p:animRot by="{by}">{bhvr("r", dur)}</p:animRot>'
    else:
        xml = f'<p:animScale>{bhvr(None, dur)}<p:by x="150000" y="150000"/></p:animScale>'
    return xml, next_id


_EMPTY_TIMING = (
    "<p:timing><p:tnLst><p:par>"
    '<p:cTn id="1" dur="indefinite" restart="never" nodeType="tmRoot"/>'
    "</p:par></p:tnLst></p:timing>"
)


def _retarget_timing(raw_xml: str, resolved_ids: dict[str, str]) -> str:
    """Point a kept ``<p:timing>`` at the ids its shapes are saved with."""
    root = ET.fromstring(raw_xml)
    for elem in root.iter():
        spid = elem.get("spid")
        if spid is None:
            continue
        if spid not in resolved_ids:
            # The shape was deleted: its timeline has nothing left to act on.
            logger.info("Dropping slide timing: it targets shape %s, which is gone", spid)
            return _EMPTY_TIMING
        elem.set("spid", resolved_ids[spid])
    return ET.tostring(root, encoding="unicode")


def _click_groups(
    animations: list[Animation],
    resolved_ids: dict[str, str],
    c_tn_id: int,
    wait: str = "indefinite",
) -> tuple[list[str], int]:
    """One ``<p:par>`` per click, each effect in its own ``<p:par>``; also the next free id.

    A group waits ``wait`` for its start: "indefinite" is the next click on the slide.
    """
    nodes: list[str] = []
    groups: list[list[str]] = []
    for a in animations:
        sh_id = resolved_ids.get(a.sid, a.sid)
        if a.cls == "entr":
            pid = ENTR_TO_PID.get(a.eff, 10)
        elif a.cls == "exit":
            pid = EXIT_TO_PID.get(a.eff, ENTR_TO_PID.get(a.eff, 10))
        elif a.cls == "emph":
            pid = EMPH_TO_PID.get(a.eff, 6)
        elif a.cls == "path":
            pid = 0
        else:
            pid = 10

        sub = DIR_TO_SUB.get(a.dir, 0)
        node_type = (
            "clickEffect"
            if a.start == "click"
            else ("afterEffect" if a.start == "after" else "withEffect")
        )
        dur = max(1, int(a.dur if a.dur is not None else 500))
        delay = int(a.delay or 0)
        para_xml = f'<p:pRg st="{a.para}"/>' if a.para is not None else ""
        tgt = f'<p:tgtEl><p:spTgt spid="{sh_id}">{para_xml}</p:spTgt></p:tgtEl>'

        effect_id = c_tn_id
        c_tn_id += 1
        behaviors, c_tn_id = _animation_behaviors(a, tgt, dur, c_tn_id)
        effect = (
            f'<p:par><p:cTn id="{effect_id}" presetID="{pid}" presetClass="{a.cls}" '
            f'presetSubtype="{sub}" fill="hold" nodeType="{node_type}" dur="{dur}">'
            f'<p:stCondLst><p:cond delay="{delay}"/></p:stCondLst>'
            f"<p:childTnLst>{behaviors}</p:childTnLst>"
            "</p:cTn></p:par>"
        )
        if a.start == "click" or not groups:
            groups.append([])
        groups[-1].append(effect)

    for effects in groups:
        group_id = c_tn_id
        inner_id = c_tn_id + 1
        c_tn_id += 2
        nodes.append(
            f'<p:par><p:cTn id="{group_id}" fill="hold">'
            f'<p:stCondLst><p:cond delay="{wait}"/></p:stCondLst><p:childTnLst>'
            f'<p:par><p:cTn id="{inner_id}" fill="hold">'
            '<p:stCondLst><p:cond delay="0"/></p:stCondLst>'
            f"<p:childTnLst>{''.join(effects)}</p:childTnLst>"
            "</p:cTn></p:par>"
            "</p:childTnLst></p:cTn></p:par>"
        )
    return nodes, c_tn_id


def timing_to_xml(slide: Slide, resolved_ids: dict[str, str]) -> str:
    """Generate PresentationML <p:timing> node for media playback and animations."""
    # A plain picture also carries a media item (media_type "image"); only sound and video play.
    media_shapes = [
        sh
        for sh in slide.shapes
        if sh.media_item and (sh.media_item.is_audio or sh.media_item.is_video)
    ]
    animations = getattr(slide, "animations", []) or []

    if not media_shapes and not animations:
        if getattr(slide, "raw_timing_xml", None):
            return _retarget_timing(slide.raw_timing_xml, resolved_ids)
        if getattr(slide, "has_timing", False):
            return _EMPTY_TIMING
        return ""

    # CT_TimeNodeList takes <p:audio>/<p:video>, never a bare <p:cMediaNode>. They sit beside
    # the main sequence, as PowerPoint writes them.
    media_nodes: list[str] = []
    c_tn_id = 3

    # 1. Media nodes
    for sh in media_shapes:
        sh_id = resolved_ids.get(sh.id, "2")
        pb = sh.media_item.playback if sh.media_item else None
        vol = int((pb.volume if pb else 0.8) * 100000)
        show_when_stopped = "0" if (pb and pb.hide_while_not_playing) else "1"
        repeat_attr = ' repeatCount="indefinite"' if (pb and pb.loop) else ""

        media_tag = "p:audio" if sh.media_item.is_audio else "p:video"
        start_delay = "0" if (pb and pb.auto_play) else "indefinite"

        media_nodes.append(
            f'<{media_tag}><p:cMediaNode vol="{vol}" showWhenStopped="{show_when_stopped}">'
            f'<p:cTn id="{c_tn_id}" fill="hold"{repeat_attr}>'
            f'<p:stCondLst><p:cond delay="{start_delay}"/></p:stCondLst>'
            f"</p:cTn>"
            f'<p:tgtEl><p:spTgt spid="{sh_id}"/></p:tgtEl>'
            f"</p:cMediaNode></{media_tag}>"
        )
        c_tn_id += 1

    # 2. The main sequence, then one interactive sequence per trigger shape.
    nodes, c_tn_id = _click_groups(
        [a for a in animations if not a.trigger_sid], resolved_ids, c_tn_id
    )
    triggers: dict[str, list[Animation]] = {}
    for a in animations:
        if a.trigger_sid:
            triggers.setdefault(a.trigger_sid, []).append(a)
    interactive = ""
    for sid, effects in triggers.items():
        target = resolved_ids.get(sid)
        if target is None:  # the trigger was deleted, and its effects with it
            continue
        seq_id = c_tn_id
        groups_xml, c_tn_id = _click_groups(effects, resolved_ids, c_tn_id + 1, wait="0")
        click = (
            '<p:cond evt="onClick" delay="0"><p:tgtEl>'
            f'<p:spTgt spid="{target}"/></p:tgtEl></p:cond>'
        )
        interactive += (
            f'<p:seq concurrent="1" nextAc="seek"><p:cTn id="{seq_id}" restart="whenNotActive" '
            'fill="hold" evtFilter="cancelBubble" nodeType="interactiveSeq">'
            f"<p:stCondLst>{click}</p:stCondLst>"
            '<p:endSync evt="end" delay="0"><p:rtn val="all"/></p:endSync>'
            f"<p:childTnLst>{''.join(groups_xml)}</p:childTnLst></p:cTn>"
            f"<p:nextCondLst>{click}</p:nextCondLst></p:seq>"
        )

    main_seq = ""
    if nodes:
        main_seq = (
            '<p:seq concurrent="1" nextAc="seek">'
            '<p:cTn id="2" dur="indefinite" nodeType="mainSeq">'
            f"<p:childTnLst>{''.join(nodes)}</p:childTnLst>"
            "</p:cTn>"
            "</p:seq>"
        )
    return (
        "<p:timing><p:tnLst><p:par>"
        '<p:cTn id="1" dur="indefinite" restart="never" nodeType="tmRoot">'
        f"<p:childTnLst>{main_seq}{interactive}{''.join(media_nodes)}</p:childTnLst>"
        "</p:cTn>"
        "</p:par></p:tnLst></p:timing>"
    )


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


def slide_to_xml(
    slide: Slide,
    design: DesignTemplate | None = None,
    media_resolver: Callable[[str], str] | None = None,
    lang: str = "en-US",
) -> str:
    """Serialize Slide model into a complete PresentationML <p:sld> XML document."""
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
        )
    finally:
        LINK_RESOLVER.reset(token)

    sp_tree = f"<p:spTree>{grp_root}{shapes_xml}</p:spTree>"
    c_sld = f"<p:cSld>{slide_bg_to_xml(slide, design, media_resolver)}{sp_tree}</p:cSld>"
    clr_map = "<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr>"
    trans_xml = transition_to_xml(slide.transition)
    timing_xml = timing_to_xml(slide, resolved_ids)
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
