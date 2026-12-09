# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""In-place patches of theme, slide master and presProps parts for lossless saving.

Only the elements the model owns are rewritten; everything else in the part
(effects, extension lists, vendor markup) is kept as it was loaded.
"""

from __future__ import annotations

import logging

from atboffice.modules.presentation.io.xml_utils import NS_A, NS_P, XML_DECL, fill_to_xml
from atboffice.modules.presentation.models.designs import DesignTemplate
from atboffice.modules.presentation.models.presentation import SlideShowSettings
from atboffice.vfs import etree as ET

logger = logging.getLogger(__name__)

_A = f"{{{NS_A}}}"
_P = f"{{{NS_P}}}"


def _serialize(root: ET.Element) -> bytes:
    return f"{XML_DECL}{ET.tostring(root, encoding='unicode')}".encode()


def patch_theme_xml(xml_bytes: bytes, design: DesignTemplate) -> bytes:
    """Write the design's colour scheme and major/minor Latin fonts into a theme part."""
    root = ET.fromstring(xml_bytes)
    scheme = root.find(f".//{_A}clrScheme")
    if scheme is not None:
        for slot, value in design.colors.to_dict().items():
            el = scheme.find(f"{_A}{slot}")
            if el is None or not value:
                continue
            hex_val = value.lstrip("#").upper()[:6]
            current = el.find(f"{_A}srgbClr")
            sys_clr = el.find(f"{_A}sysClr")
            if current is not None and current.get("val", "").upper() == hex_val:
                continue
            if sys_clr is not None and sys_clr.get("lastClr", "").upper() == hex_val:
                continue
            for child in list(el):
                el.remove(child)
            ET.SubElement(el, f"{_A}srgbClr", val=hex_val)
    fonts = root.find(f".//{_A}fontScheme")
    if fonts is not None:
        for kind in ("major", "minor"):
            face = design.fonts.get(kind)
            latin = fonts.find(f"{_A}{kind}Font/{_A}latin")
            if face and latin is not None:
                latin.set("typeface", face)
    return _serialize(root)


def patch_master_bg_xml(xml_bytes: bytes, design: DesignTemplate) -> bytes:
    """Replace the slide master's ``<p:bg>`` with the design background.

    Picture fills need a relationship the model does not track, so they are left as loaded.
    """
    bg = design.bg
    if bg is None or bg.type not in ("none", "solid", "grad", "patt"):
        return xml_bytes
    root = ET.fromstring(xml_bytes)
    c_sld = root.find(f"{_P}cSld")
    if c_sld is None:
        return xml_bytes
    old = c_sld.find(f"{_P}bg")
    if old is not None:
        c_sld.remove(old)
    frag = (
        f'<p:bg xmlns:p="{NS_P}" xmlns:a="{NS_A}"><p:bgPr>'
        f"{fill_to_xml(bg, design)}<a:effectLst/></p:bgPr></p:bg>"
    )
    c_sld.insert(0, ET.fromstring(frag))
    return _serialize(root)


def patch_pres_props_xml(xml_bytes: bytes | None, show: SlideShowSettings) -> bytes:
    """Write Set Up Show options into ``ppt/presProps.xml`` (``p:showPr``)."""
    if xml_bytes:
        root = ET.fromstring(xml_bytes)
    else:
        root = ET.fromstring(f'<p:presentationPr xmlns:p="{NS_P}" xmlns:a="{NS_A}"/>')
    show_pr = root.find(f"{_P}showPr")
    if show_pr is None:
        show_pr = ET.Element(f"{_P}showPr")
        root.insert(0, show_pr)
    for attr in ("loop", "showAnimation", "useTimings", "showNarration"):
        show_pr.attrib.pop(attr, None)
    if show.loop:
        show_pr.set("loop", "1")
    if show.no_anim:
        show_pr.set("showAnimation", "0")
    if getattr(show, "no_narration", False):
        show_pr.set("showNarration", "0")
    if not show.use_timings:
        show_pr.set("useTimings", "0")
    # Mode: <p:present/>, <p:browse/> or <p:kiosk/>.
    for tag in ("present", "kiosk", "browse"):
        el = show_pr.find(f"{_P}{tag}")
        if el is not None:
            show_pr.remove(el)
    mode_tag = (
        "kiosk" if show.kiosk else ("browse" if getattr(show, "window_mode", False) else "present")
    )
    mode = ET.Element(f"{_P}{mode_tag}")
    show_pr.insert(0, mode)
    # Slide range: <p:sldAll/> or <p:sldRg st end/>.
    for tag in ("sldAll", "sldRg"):
        el = show_pr.find(f"{_P}{tag}")
        if el is not None:
            show_pr.remove(el)
    if show.from_slide > 0 and show.to_slide >= show.from_slide:
        rng = ET.Element(f"{_P}sldRg", st=str(show.from_slide), end=str(show.to_slide))
    else:
        rng = ET.Element(f"{_P}sldAll")
    show_pr.insert(1, rng)
    pen = show_pr.find(f"{_P}penClr")
    if pen is not None:
        show_pr.remove(pen)
    pen = ET.Element(f"{_P}penClr")
    ET.SubElement(pen, f"{_A}srgbClr", val=show.pen_color.lstrip("#").upper()[:6])
    show_pr.insert(2, pen)
    return _serialize(root)


def read_show_settings(xml_bytes: bytes) -> SlideShowSettings:
    """Parse ``p:showPr`` from a presProps part."""
    root = ET.fromstring(xml_bytes)
    show = SlideShowSettings()
    show_pr = root.find(f"{_P}showPr")
    if show_pr is None:
        return show
    show.loop = show_pr.get("loop") in ("1", "true")
    show.no_anim = show_pr.get("showAnimation") in ("0", "false")
    show.no_narration = show_pr.get("showNarration") in ("0", "false")
    show.use_timings = show_pr.get("useTimings") not in ("0", "false")
    show.kiosk = show_pr.find(f"{_P}kiosk") is not None
    show.window_mode = show_pr.find(f"{_P}browse") is not None
    rng = show_pr.find(f"{_P}sldRg")
    if rng is not None:
        try:
            show.from_slide = int(rng.get("st", "0"))
            show.to_slide = int(rng.get("end", "0"))
        except ValueError:
            logger.debug("Ignoring malformed slide range in presProps: %r", dict(rng.attrib))
    clr = show_pr.find(f"{_P}penClr/{_A}srgbClr")
    if clr is not None and clr.get("val"):
        show.pen_color = f"#{clr.get('val', 'FF0000').upper()}"
    return show
