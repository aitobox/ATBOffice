# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""PPTX reader: text bodies, paragraphs, runs, masters, layouts and placeholder inheritance."""

from __future__ import annotations

import copy
import logging
import math
from typing import Any

from atboffice.drawing.effect_list import read_effects
from atboffice.modules.presentation.io import alternate_content as mce
from atboffice.modules.presentation.io.picture_bullets import read_picture_bullet
from atboffice.modules.presentation.io.pptx_common import (
    EMUS_PER_PT,
    NS_A,
    REL_SLIDE_MASTER,
    REL_THEME,
    LayoutInfo,
    MasterInfo,
    PlaceholderTemplate,
    _get_attr,
    _get_child,
    _get_children,
    _local_tag,
    _resolve_path,
    _theme_typeface,
    emu_to_pt,
    has_geometry,
    safe_float,
    safe_int,
)
from atboffice.modules.presentation.io.source_bullets import bullet_source
from atboffice.modules.presentation.io.text_gradient_fill import gradient_details
from atboffice.modules.presentation.io.text_picture_fill import picture_text_gradient, text_picture
from atboffice.modules.presentation.models.shape import (
    Fill,
    PlaceholderInfo,
    Shape,
)
from atboffice.modules.presentation.models.text import (
    OUTLINE_CHOICES,
    BulletInfo,
    Paragraph,
    Run,
    TabStop,
    TextBody,
    grad_mid_color,
    inherited_size_source,
    outline_from_dict,
)
from atboffice.modules.writer.models.math_linear import nodes_to_linear
from atboffice.modules.writer.models.omml import parse_omml
from atboffice.vfs import etree as ET

logger = logging.getLogger(__name__)

#: The effects of text with a model of their own; the others are kept as they were read.
RUN_EFFECTS = frozenset({"outerShdw"})


def _bullet_char(p_pr: Any, bu_char: Any) -> str:
    """The bullet character, with Symbol/Wingdings codes mapped to the Unicode glyph.

    ``<a:buFont typeface="Wingdings"/><a:buChar char="q"/>`` is the square ❑, not a q.
    """
    char = _get_attr(bu_char, "char", "•") or "•"
    bu_font = _get_child(p_pr, "buFont")
    typeface = (_get_attr(bu_font, "typeface") or "") if bu_font is not None else ""
    if any(k in typeface.lower() for k in ("symbol", "wingdings", "webdings")):
        from atboffice.modules.writer.layout.portions import map_symbol_char

        return map_symbol_char(char, typeface) or char
    return char


def _settle_bullet_color(props: dict[str, Any], *levels: dict[str, Any]) -> None:
    """Give a paragraph's bullet its colour (#1166).

    The colour is inherited apart from the bullet: the paragraph's own ``buClr`` comes first,
    then that of the first of ``levels`` that has one. An empty one is ``a:buClrTx``: the
    bullet looks like the text.
    """
    color = next((lv["buClr"] for lv in (props, *levels) if "buClr" in lv), "")
    props.pop("buClr", None)
    bullet = props.get("bu")
    if isinstance(bullet, dict) and bullet.get("t", "none") != "none":
        bullet.pop("c", None)
        if color:
            bullet["c"] = color


_TAB_UNITS_PT = {"mm": 72 / 25.4, "cm": 72 / 2.54, "in": 72.0, "pt": 1.0, "pc": 12.0, "pi": 12.0}


def _tab_position(raw: str) -> float:
    """An ``ST_Coordinate32`` in points: EMUs, or a number with a unit in Strict files."""
    raw = raw.strip()
    scale = _TAB_UNITS_PT.get(raw[-2:])
    if scale is not None:
        return safe_float(raw[:-2], math.nan) * scale
    return safe_float(raw, math.nan) / EMUS_PER_PT


def _tab_list(p_pr: ET.Element) -> list[dict[str, Any]] | None:
    """The ``a:tabLst`` of a paragraph or list level; None when it has none.

    An empty list is kept: it takes away the tab stops the paragraph would inherit.
    """
    tab_lst = _get_child(p_pr, "tabLst")
    if tab_lst is None:
        return None
    found = (
        TabStop.from_dict(
            {"pos": _tab_position(_get_attr(tab, "pos") or ""), "algn": _get_attr(tab, "algn")}
        )
        for tab in _get_children(tab_lst, "tab")
    )
    return [stop.to_dict() for stop in found if stop is not None]


_ON, _OFF = ("1", "true", "on"), ("0", "false", "off")


def _direction(p_pr: ET.Element) -> bool | None:
    """``rtl`` of a paragraph or list level; None when it is not said."""
    value = _get_attr(p_pr, "rtl")
    return True if value in _ON else False if value in _OFF else None


def _inherit_direction(props: dict[str, Any], *levels: dict[str, Any]) -> None:
    """Take ``rtl`` from the first of ``levels`` that says it.

    Left to right is what a paragraph is without it, so only the other way is noted.
    """
    if "rtl" not in props and next((lv["rtl"] for lv in levels if "rtl" in lv), False):
        props["rtl"] = True


def _src_get(src: Any, key: str) -> Any:
    """Read a run property from a parsed Run or a style-level dict."""
    if src is None:
        return None
    if isinstance(src, dict):
        return src.get(key)
    return getattr(src, key, None)


def _inherit_text_fill(r: Run, *sources: Any) -> None:
    """Give a run without its own fill the first solid colour or gradient found."""
    if r.color is not None or r.grad is not None:
        return
    for src in sources:
        grad = _src_get(src, "grad")
        if grad:
            r.grad = copy.deepcopy(grad)
            r.color = grad_mid_color(grad)
            return
        color = _src_get(src, "color")
        if color is not None:
            r.color = color
            return


def _char_spacing(r_pr: Any) -> float | None:
    """``spc`` of an a:rPr/a:defRPr in points, or None when unset or malformed."""
    raw = _get_attr(r_pr, "spc")
    if raw is None:
        return None
    try:
        return round(float(raw) / 100.0, 2)
    except ValueError:
        logger.debug("Ignoring malformed character spacing %r", raw)
        return None


def _inherit_spacing(r: Run, *sources: Any) -> None:
    """Give a run without its own character spacing the first one found."""
    if r.spc is None:
        r.spc = next((v for v in (_src_get(s, "spc") for s in sources) if v is not None), None)


def _inherit_cap(r: Run, *sources: Any) -> None:
    """Give a run without its own cap the first cap found ("none" stops the search)."""
    if r.cap is not None:
        return
    for src in sources:
        cap = _src_get(src, "cap")
        if cap in ("all", "small"):
            r.cap = cap
            return
        if cap == "none":
            return


# Master and layout shapes that are drawn on every slide using them.
_INSET_ATTRS = ("lIns", "tIns", "rIns", "bIns")
_DECORATION_TAGS = ("sp", "cxnSp", "pic", "graphicFrame", "grpSp", "AlternateContent")
_OTHER_STYLE_PLACEHOLDERS = frozenset({"dt", "ftr", "sldNum", "hdr"})


class PptxTextParserMixin:
    """Reads text, masters and layouts, and applies placeholder text inheritance."""

    def _bullet_color(self, p_pr: ET.Element) -> str | None:
        """``a:buClr`` as a colour, "" for ``a:buClrTx``, None when neither is there."""
        color = self._extract_color(_get_child(p_pr, "buClr"))
        if color:
            return str(color)
        return "" if _get_child(p_pr, "buClrTx") is not None else None

    def _picture_bullet(
        self, p_pr: ET.Element, rel_map: dict[str, Any] | None
    ) -> dict[str, Any] | None:
        return read_picture_bullet(
            p_pr,
            rel_map,
            self._read_media_part,  # type: ignore[attr-defined]
        )

    def _parse_style_levels(
        self, style_elem: ET.Element | None, rel_map: dict[str, Any] | None = None
    ) -> dict[int, dict[str, Any]]:
        """Parse paragraph and run styles for levels 1..9 from a txStyles or lstStyle element.

        ``rel_map`` holds the relationships of its part, for picture bullets.
        """
        levels: dict[int, dict[str, Any]] = {}
        if style_elem is None:
            return levels
        for lvl_idx in range(1, 10):
            lvl_elem = _get_child(style_elem, f"lvl{lvl_idx}pPr")
            if lvl_elem is None:
                continue
            props: dict[str, Any] = {}
            algn = _get_attr(lvl_elem, "algn")
            if algn:
                props["algn"] = algn
            rtl = _direction(lvl_elem)
            if rtl is not None:
                props["rtl"] = rtl
            mar_l = _get_attr(lvl_elem, "marL")
            if mar_l is not None:
                props["marL"] = emu_to_pt(mar_l)
            indent = _get_attr(lvl_elem, "indent")
            if indent is not None:
                props["indent"] = emu_to_pt(indent)
            def_tab = _get_attr(lvl_elem, "defTabSz")
            if def_tab is not None:
                props["defTabSz"] = emu_to_pt(def_tab)
            tab_lst = _tab_list(lvl_elem)
            if tab_lst is not None:
                props["tabLst"] = tab_lst

            def _parse_spacing(spc_elem: ET.Element | None) -> dict[str, float] | None:
                if spc_elem is None:
                    return None
                pct_elem = _get_child(spc_elem, "spcPct")
                if pct_elem is not None:
                    try:
                        return {"pct": float(_get_attr(pct_elem, "val", 0)) / 1000.0}
                    except (ValueError, TypeError):
                        return None
                pts_elem = _get_child(spc_elem, "spcPts")
                if pts_elem is not None:
                    try:
                        return {"pts": float(_get_attr(pts_elem, "val", 0)) / 100.0}
                    except (ValueError, TypeError):
                        return None
                return None

            ln_spc = _parse_spacing(_get_child(lvl_elem, "lnSpc"))
            if ln_spc:
                props["lnSpc"] = ln_spc
            spc_bef = _parse_spacing(_get_child(lvl_elem, "spcBef"))
            if spc_bef:
                props["spcBef"] = spc_bef
            spc_aft = _parse_spacing(_get_child(lvl_elem, "spcAft"))
            if spc_aft:
                props["spcAft"] = spc_aft

            bu_char = _get_child(lvl_elem, "buChar")
            bu_auto = _get_child(lvl_elem, "buAutoNum")
            if bu_char is not None:
                props["bu"] = {"t": "char", "ch": _bullet_char(lvl_elem, bu_char)}
            elif bu_auto is not None:
                scheme = _get_attr(bu_auto, "type") or "arabicPeriod"
                try:
                    start = int(_get_attr(bu_auto, "startAt") or 1)
                except (TypeError, ValueError):
                    start = 1
                bu_d: dict[str, Any] = {"t": "auto", "ch": "1.", "scheme": scheme}
                if start != 1:
                    bu_d["start"] = start
                props["bu"] = bu_d
            elif _get_child(lvl_elem, "buNone") is not None:
                props["bu"] = {"t": "none"}
            elif (bu_pic := self._picture_bullet(lvl_elem, rel_map)) is not None:
                props["bu"] = {"t": "blip", "pic": bu_pic}
            bu_color = self._bullet_color(lvl_elem)
            if bu_color is not None:
                props["buClr"] = bu_color
                if bu_color and props.get("bu", {}).get("t", "none") != "none":
                    props["bu"]["c"] = bu_color

            def_r_pr = _get_child(lvl_elem, "defRPr")
            if def_r_pr is not None:
                sz = _get_attr(def_r_pr, "sz")
                if sz:
                    try:
                        props["sz"] = round(float(sz) / 100.0, 1)
                    except ValueError:
                        logger.debug("Ignoring malformed font size", exc_info=True)
                b_val = _get_attr(def_r_pr, "b")
                if b_val in ("1", "true", "on"):
                    props["b"] = True
                i_val = _get_attr(def_r_pr, "i")
                if i_val in ("1", "true", "on"):
                    props["i"] = True
                latin = _get_child(def_r_pr, "latin")
                if latin is not None:
                    props["font"] = _get_attr(latin, "typeface")
                solid_fill = _get_child(def_r_pr, "solidFill")
                if solid_fill is not None:
                    clr = self._extract_color(solid_fill)
                    if clr:
                        props["color"] = clr
                else:
                    grad = self._run_gradient(_get_child(def_r_pr, "gradFill"))
                    if grad is not None:
                        props["grad"] = grad
                cap = _get_attr(def_r_pr, "cap")
                if cap in ("all", "small", "none"):
                    props["cap"] = cap
                spc = _char_spacing(def_r_pr)
                if spc is not None:
                    props["spc"] = spc
            levels[lvl_idx - 1] = props
        return levels

    def _extract_placeholders_from_tree(
        self, sp_tree: ET.Element | None, rel_map: dict[str, Any] | None = None
    ) -> list[PlaceholderTemplate]:
        """Extract placeholder shapes and properties from an spTree element."""
        placeholders: list[PlaceholderTemplate] = []
        if sp_tree is None:
            return placeholders
        for sp in sp_tree:
            if _local_tag(sp.tag) != "sp":
                continue
            nv_sp_pr = _get_child(sp, "nvSpPr")
            c_nv_pr = _get_child(nv_sp_pr, "cNvPr") if nv_sp_pr is not None else None
            nv_pr = _get_child(nv_sp_pr, "nvPr") if nv_sp_pr is not None else None
            ph_elem = _get_child(nv_pr, "ph") if nv_pr is not None else None
            if ph_elem is None:
                continue

            ph_type = _get_attr(ph_elem, "type", "body") or "body"
            ph_idx = safe_int(_get_attr(ph_elem, "idx", "0"), 0)
            sp_id = _get_attr(c_nv_pr, "id", "") or ""

            sp_pr = _get_child(sp, "spPr")
            xfrm = None
            if sp_pr is not None and _get_child(sp_pr, "xfrm") is not None:
                xfrm = self._parse_transform(sp_pr)
            fill = self._parse_fill(sp_pr) if sp_pr is not None else None
            line = self._parse_line(sp_pr) if sp_pr is not None else None
            tx_body = _get_child(sp, "txBody")
            text_body = self._parse_text_body(tx_body) if tx_body is not None else None
            lst_el = _get_child(tx_body, "lstStyle") if tx_body is not None else None

            geom, adj, custom_path = (
                self._parse_geometry_with_adj(sp_pr) if has_geometry(sp_pr) else ("", None, None)
            )

            placeholders.append(
                PlaceholderTemplate(
                    type=ph_type,
                    idx=ph_idx,
                    shape_id=sp_id,
                    xfrm=xfrm,
                    fill=fill,
                    line=line,
                    text_body=text_body,
                    custom_prompt=_get_attr(ph_elem, "hasCustomPrompt") in ("1", "true"),
                    lst_levels=self._parse_style_levels(lst_el, rel_map)
                    if lst_el is not None
                    else {},
                    geom=geom,
                    adj=adj,
                    custom_path=custom_path,
                )
            )
        return placeholders

    def _load_master(self, master_path: str) -> MasterInfo | None:
        """Load and cache slideMaster.xml, its placeholders, and text style hierarchies."""
        if master_path in self._masters:
            return self._masters[master_path]
        if not self.package.has_part(master_path):
            return None
        try:
            m_bytes = self.package.read_part(master_path)
            m_xml = ET.fromstring(m_bytes)
            m_rels = self.package.get_relationships(master_path)

            theme_rel = next(
                (r for r in m_rels if r.type == REL_THEME or r.type.endswith("/theme")),
                None,
            )
            major_font = None
            minor_font = None
            t_path = ""
            if theme_rel:
                t_path = _resolve_path(master_path, theme_rel.target)
                major_font, minor_font = self._load_theme_fonts(t_path)

            clr_map_elem = _get_child(m_xml, "clrMap")
            m_clr_map: dict[str, str] = {}
            if clr_map_elem is not None:
                for k in (
                    "bg1",
                    "tx1",
                    "bg2",
                    "tx2",
                    "accent1",
                    "accent2",
                    "accent3",
                    "accent4",
                    "accent5",
                    "accent6",
                    "hlink",
                    "folHlink",
                ):
                    v = _get_attr(clr_map_elem, k)
                    if v:
                        m_clr_map[k] = v

            c_sld = _get_child(m_xml, "cSld")
            sp_tree = _get_child(c_sld, "spTree") if c_sld is not None else None
            m_rel_map = {r.id: r for r in m_rels}
            phs = self._extract_placeholders_from_tree(sp_tree, m_rel_map)

            m_decos: list[Shape] = []
            if sp_tree is not None:
                for child in sp_tree:
                    ltag = _local_tag(child.tag)
                    if ltag in _DECORATION_TAGS:
                        has_ph = any(_local_tag(sub.tag) == "ph" for sub in child.iter())
                        if not has_ph:
                            sh = self._parse_shape(child, master_path, m_rel_map)
                            if sh:
                                m_decos.append(sh)

            m_bg: Fill | None = None
            if c_sld is not None:
                m_bg = self._parse_background(
                    _get_child(c_sld, "bg"), master_path, m_rel_map, t_path, clr_map=m_clr_map
                )

            tx_styles = _get_child(m_xml, "txStyles")
            t_style = self._parse_style_levels(
                _get_child(tx_styles, "titleStyle") if tx_styles is not None else None,
                m_rel_map,
            )
            b_style = self._parse_style_levels(
                _get_child(tx_styles, "bodyStyle") if tx_styles is not None else None,
                m_rel_map,
            )
            o_style = self._parse_style_levels(
                _get_child(tx_styles, "otherStyle") if tx_styles is not None else None,
                m_rel_map,
            )

            info = MasterInfo(
                master_path=master_path,
                placeholders=phs,
                title_style=t_style,
                body_style=b_style,
                other_style=o_style,
                major_font=major_font,
                minor_font=minor_font,
                decorations=m_decos,
                bg=m_bg,
                clr_map=m_clr_map,
                theme_path=t_path,
            )
            self._masters[master_path] = info
            return info
        except Exception:
            return None

    def _load_layout(self, layout_path: str) -> LayoutInfo | None:
        """Load and cache slideLayout.xml, its link to master, and its placeholder shapes."""
        if layout_path in self._layouts:
            return self._layouts[layout_path]
        if not self.package.has_part(layout_path):
            return None
        try:
            l_bytes = self.package.read_part(layout_path)
            l_xml = ET.fromstring(l_bytes)
            l_rels = self.package.get_relationships(layout_path)

            m_rel = next(
                (
                    r
                    for r in l_rels
                    if r.type == REL_SLIDE_MASTER or r.type.endswith("/slideMaster")
                ),
                None,
            )
            master_info = None
            if m_rel:
                m_path = _resolve_path(layout_path, m_rel.target)
                master_info = self._load_master(m_path)

            c_sld = _get_child(l_xml, "cSld")
            sp_tree = _get_child(c_sld, "spTree") if c_sld is not None else None
            l_rel_map = {r.id: r for r in l_rels}
            phs = self._extract_placeholders_from_tree(sp_tree, l_rel_map)

            l_decos: list[Shape] = []
            if sp_tree is not None:
                for child in sp_tree:
                    ltag = _local_tag(child.tag)
                    if ltag in _DECORATION_TAGS:
                        has_ph = any(_local_tag(sub.tag) == "ph" for sub in child.iter())
                        if not has_ph:
                            sh = self._parse_shape(child, layout_path, l_rel_map)
                            if sh:
                                l_decos.append(sh)

            clr_map_ovr_elem = _get_child(l_xml, "clrMapOvr")
            l_clr_map_ovr: dict[str, str] = {}
            if clr_map_ovr_elem is not None:
                ovr_el = _get_child(clr_map_ovr_elem, "overrideClrMapping")
                if ovr_el is not None:
                    for k in (
                        "bg1",
                        "tx1",
                        "bg2",
                        "tx2",
                        "accent1",
                        "accent2",
                        "accent3",
                        "accent4",
                        "accent5",
                        "accent6",
                        "hlink",
                        "folHlink",
                    ):
                        v = _get_attr(ovr_el, k)
                        if v:
                            l_clr_map_ovr[k] = v

            l_bg: Fill | None = None
            if c_sld is not None:
                l_bg = self._parse_background(
                    _get_child(c_sld, "bg"),
                    layout_path,
                    l_rel_map,
                    master_info.theme_path if master_info else "",
                    clr_map=master_info.clr_map if master_info else None,
                    clr_map_ovr=l_clr_map_ovr,
                )

            show_master = _get_attr(l_xml, "showMasterSp") != "0"
            l_type = _get_attr(l_xml, "type", "") or ""

            info = LayoutInfo(
                layout_path=layout_path,
                master=master_info,
                placeholders=phs,
                decorations=l_decos,
                bg=l_bg,
                show_master=show_master,
                layout_type=l_type,
                name=(_get_attr(c_sld, "name", "") or "") if c_sld is not None else "",
                clr_map_ovr=l_clr_map_ovr,
            )
            self._layouts[layout_path] = info
            return info
        except Exception:
            return None

    def _match_layout_ph(
        self, layout_phs: list[PlaceholderTemplate], ph: PlaceholderInfo
    ) -> PlaceholderTemplate | None:
        """Find matching placeholder in slideLayout."""
        for lp in layout_phs:
            if lp.type == ph.type and lp.idx == ph.idx:
                return lp
        t = ph.type or "body"
        want = (
            ["title", "ctrTitle"]
            if t in ("title", "ctrTitle")
            else (["body", "obj"] if t in ("body", "obj", "subTitle") else [t])
        )
        for w in want:
            for lp in layout_phs:
                if lp.type == w:
                    return lp
        return None

    def _match_master_ph(
        self, master_phs: list[PlaceholderTemplate], ph_type: str
    ) -> PlaceholderTemplate | None:
        """Find matching placeholder in slideMaster by type."""
        t = ph_type or "obj"
        want = (
            ["title", "ctrTitle"]
            if t in ("title", "ctrTitle")
            else ([t] if t in ("dt", "ftr", "sldNum", "hdr") else ["body", "obj"])
        )
        for w in want:
            for mp in master_phs:
                if mp.type == w:
                    return mp
        return None

    def _apply_placeholder_text_inheritance(
        self,
        text_body: TextBody,
        ph: PlaceholderInfo,
        layout_info: LayoutInfo | None,
        lp: PlaceholderTemplate | None,
        mp: PlaceholderTemplate | None,
    ) -> None:
        """Inherit missing font sizes, typefaces, colors, and alignments from layout and master."""
        master_info = layout_info.master if layout_info else None
        ph_type = ph.type or "body"
        is_title = ph_type in ("title", "ctrTitle")

        style_dict: dict[int, dict[str, Any]] = {}
        default_font = None
        if master_info:
            if is_title:
                style_dict = master_info.title_style
            elif ph_type in _OTHER_STYLE_PLACEHOLDERS:
                # Date, footer, slide number and header text take the master's
                # otherStyle, not bodyStyle (whose bullets they never show).
                style_dict = master_info.other_style
            else:
                style_dict = master_info.body_style
            default_font = master_info.major_font if is_title else master_info.minor_font

        lp_paras = lp.text_body.paragraphs if (lp and lp.text_body) else []
        mp_paras = mp.text_body.paragraphs if (mp and mp.text_body) else []

        # Inherit bodyPr properties if missing on shape text_body
        lp_tb = lp.text_body if lp else None
        mp_tb = mp.text_body if mp else None

        text_body.insets = tuple(
            next(
                (tb.insets[side] for tb in (text_body, lp_tb, mp_tb) if tb and tb.own_insets[side]),
                text_body.insets[side],
            )
            for side in range(4)
        )

        if text_body.anchor == "t":
            if lp_tb and lp_tb.anchor != "t":
                text_body.anchor = lp_tb.anchor
            elif mp_tb and mp_tb.anchor != "t":
                text_body.anchor = mp_tb.anchor

        if not text_body.anchor_ctr:
            if lp_tb and lp_tb.anchor_ctr:
                text_body.anchor_ctr = True
            elif mp_tb and mp_tb.anchor_ctr:
                text_body.anchor_ctr = True

        if text_body.autofit == "none" and not text_body.no_autofit:
            if lp_tb and lp_tb.autofit != "none":
                text_body.autofit = lp_tb.autofit
            elif mp_tb and mp_tb.autofit != "none":
                text_body.autofit = mp_tb.autofit

        if not text_body.has_explicit_font_scale and not text_body.no_autofit:
            if lp_tb and lp_tb.has_explicit_font_scale:
                text_body.font_scale = lp_tb.font_scale
                text_body.ln_spc_reduction = lp_tb.ln_spc_reduction
                text_body.has_explicit_font_scale = True
            elif mp_tb and mp_tb.has_explicit_font_scale:
                text_body.font_scale = mp_tb.font_scale
                text_body.ln_spc_reduction = mp_tb.ln_spc_reduction
                text_body.has_explicit_font_scale = True

        if text_body.cols <= 1 and not text_body.has_explicit_cols:
            if lp_tb and lp_tb.cols > 1:
                text_body.cols = lp_tb.cols
                text_body.col_gap = lp_tb.col_gap
                text_body.rtl_col = lp_tb.rtl_col
            elif mp_tb and mp_tb.cols > 1:
                text_body.cols = mp_tb.cols
                text_body.col_gap = mp_tb.col_gap
                text_body.rtl_col = mp_tb.rtl_col

        if text_body.vert is None:
            # "Title and Vertical Text" layouts say eaVert once, on the layout.
            text_body.vert = (lp_tb.vert if lp_tb else None) or (mp_tb.vert if mp_tb else None)
        if text_body.vert == "horz" and not (
            (lp_tb and lp_tb.vert not in (None, "horz"))
            or (mp_tb and mp_tb.vert not in (None, "horz"))
        ):
            text_body.vert = None  # the default; only worth keeping against a vertical layout

        if text_body.body_rot is None:
            text_body.body_rot = next(
                (tb.body_rot for tb in (lp_tb, mp_tb) if tb and tb.body_rot is not None), None
            )

        if text_body.upright is None:
            text_body.upright = next(
                (tb.upright for tb in (lp_tb, mp_tb) if tb and tb.upright is not None), None
            )

        if text_body.wrap:
            if lp_tb and not lp_tb.wrap:
                text_body.wrap = False
            elif mp_tb and not mp_tb.wrap:
                text_body.wrap = False

        default_style = getattr(self, "default_text_style", {})

        is_empty = text_body.is_empty()
        custom_prompt = ""
        if is_empty and lp is not None and lp.custom_prompt and lp.text_body is not None:
            custom_prompt = lp.text_body.plain_text.strip()

        for p in text_body.paragraphs:
            lvl = p.level
            lp_p = next((x for x in lp_paras if x.level == lvl), lp_paras[0] if lp_paras else None)
            mp_p = next((x for x in mp_paras if x.level == lvl), mp_paras[0] if mp_paras else None)
            # Paragraph formatting comes from the layout's and master's lstStyle only
            lp_props = lp.lst_levels.get(lvl, {}) if lp is not None else {}
            mp_props = mp.lst_levels.get(lvl, {}) if mp is not None else {}
            def_lvl_s = default_style.get(lvl) or default_style.get(0) or {}
            master_lvl_s = style_dict.get(lvl) or style_dict.get(0) or {}
            lvl_style = copy.deepcopy(def_lvl_s)
            lvl_style.update(master_lvl_s)

            # Alignment
            if "algn" not in p.props:
                if "algn" in lp_props:
                    p.props["algn"] = lp_props["algn"]
                elif "algn" in mp_props:
                    p.props["algn"] = mp_props["algn"]
                elif "algn" in lvl_style:
                    p.props["algn"] = lvl_style["algn"]
                else:
                    # Nothing in the file aligns it: PowerPoint's default, not the
                    # app's design default (a subtitle on a body layout is left-aligned)
                    p.props["algn"] = "l"

            _inherit_direction(p.props, lp_props, mp_props, lvl_style)

            # Bullet
            if "bu" not in p.props:
                if "bu" in lp_props:
                    p.props["bu"] = copy.deepcopy(lp_props["bu"])
                elif "bu" in mp_props:
                    p.props["bu"] = copy.deepcopy(mp_props["bu"])
                elif "bu" in lvl_style:
                    p.props["bu"] = copy.deepcopy(lvl_style["bu"])
            _settle_bullet_color(p.props, lp_props, mp_props, lvl_style)

            # Left margin and indent
            if "marL" not in p.props:
                if "marL" in lp_props:
                    p.props["marL"] = lp_props["marL"]
                elif "marL" in mp_props:
                    p.props["marL"] = mp_props["marL"]
                elif "marL" in lvl_style:
                    p.props["marL"] = lvl_style["marL"]

            if "indent" not in p.props:
                if "indent" in lp_props:
                    p.props["indent"] = lp_props["indent"]
                elif "indent" in mp_props:
                    p.props["indent"] = mp_props["indent"]
                elif "indent" in lvl_style:
                    p.props["indent"] = lvl_style["indent"]

            for tab_key in ("defTabSz", "tabLst"):
                if tab_key in p.props:
                    continue
                for src_props in (lp_props, mp_props, lvl_style):
                    if tab_key in src_props:
                        p.props[tab_key] = copy.deepcopy(src_props[tab_key])
                        break

            # Spacing
            if "lnSpc" not in p.props:
                if "lnSpc" in lp_props:
                    p.props["lnSpc"] = copy.deepcopy(lp_props["lnSpc"])
                elif "lnSpc" in mp_props:
                    p.props["lnSpc"] = copy.deepcopy(mp_props["lnSpc"])
                elif "lnSpc" in lvl_style:
                    p.props["lnSpc"] = copy.deepcopy(lvl_style["lnSpc"])

            if "spcBef" not in p.props:
                if "spcBef" in lp_props:
                    p.props["spcBef"] = copy.deepcopy(lp_props["spcBef"])
                elif "spcBef" in mp_props:
                    p.props["spcBef"] = copy.deepcopy(mp_props["spcBef"])
                elif "spcBef" in lvl_style:
                    p.props["spcBef"] = copy.deepcopy(lvl_style["spcBef"])

            if "spcAft" not in p.props:
                if "spcAft" in lp_props:
                    p.props["spcAft"] = copy.deepcopy(lp_props["spcAft"])
                elif "spcAft" in mp_props:
                    p.props["spcAft"] = copy.deepcopy(mp_props["spcAft"])
                elif "spcAft" in lvl_style:
                    p.props["spcAft"] = copy.deepcopy(lvl_style["spcAft"])

            lp_r = lp_p.runs[0] if (lp_p and lp_p.runs) else None
            mp_r = mp_p.runs[0] if (mp_p and mp_p.runs) else None

            # An empty placeholder keeps no runs; cascade into a prompt run so the
            # edit view can draw its prompt in the inherited style.
            targets = p.runs
            if is_empty and p is text_body.paragraphs[0] and not p.runs:
                text_body.prompt_run = Run(text=custom_prompt)
                targets = [text_body.prompt_run]

            for r in targets:
                # Size
                if r.size is None:
                    if lp_r and lp_r.size is not None:
                        r.size = lp_r.size
                    elif mp_r and mp_r.size is not None:
                        r.size = mp_r.size
                    elif "sz" in lvl_style:
                        r.size = lvl_style["sz"]
                    r.size_inherited = r.size
                    r.size_source = inherited_size_source(ph, lvl)

                # Color (a solid colour or a gradient, whichever comes first)
                _inherit_text_fill(r, lp_r, mp_r, lvl_style)
                _inherit_cap(r, lp_r, mp_r, lvl_style)
                _inherit_spacing(r, lp_r, mp_r, lvl_style)

                # Font
                if r.font is None:
                    if lp_r and lp_r.font is not None:
                        r.font = lp_r.font
                    elif mp_r and mp_r.font is not None:
                        r.font = mp_r.font
                    elif "font" in lvl_style:
                        r.font = lvl_style["font"]
                    elif default_font:
                        r.font = default_font
                    r.font_inherited = r.font
                else:
                    r.font_inherited = None  # from the shape's own style, which is not saved

                # Bold
                if not r.bold and not r.bold_off:
                    if lp_r and lp_r.bold:
                        r.bold = True
                    elif mp_r and mp_r.bold:
                        r.bold = True
                    elif lvl_style.get("b"):
                        r.bold = True

                # Italic
                if not r.italic:
                    if lp_r and lp_r.italic:
                        r.italic = True
                    elif mp_r and mp_r.italic:
                        r.italic = True
                    elif lvl_style.get("i"):
                        r.italic = True

    def _apply_shape_text_inheritance(
        self,
        text_body: TextBody,
        layout_info: LayoutInfo | None,
        shape_elem: ET.Element | None = None,
        rel_map: dict[str, Any] | None = None,
    ) -> None:
        """Apply defaultTextStyle and master otherStyle inheritance to non-placeholder shapes."""
        master_info = layout_info.master if layout_info else None
        other_style = master_info.other_style if master_info else {}
        default_style = getattr(self, "default_text_style", {})

        shape_lst_styles: dict[int, dict[str, Any]] = {}
        if shape_elem is not None:
            tx_body_elem = _get_child(shape_elem, "txBody")
            if tx_body_elem is not None:
                lst_style_elem = _get_child(tx_body_elem, "lstStyle")
                if lst_style_elem is not None:
                    shape_lst_styles = self._parse_style_levels(lst_style_elem, rel_map)

        default_font = master_info.minor_font if master_info and master_info.minor_font else "Arial"
        theme_fonts = (
            (master_info.major_font, master_info.minor_font) if master_info else (None, None)
        )

        for p in text_body.paragraphs:
            lvl = p.level
            def_s = default_style.get(lvl) or default_style.get(0) or {}
            oth_s = other_style.get(lvl) or other_style.get(0) or {}
            own_lst_s = shape_lst_styles.get(lvl) or shape_lst_styles.get(0) or {}

            # Precedence: defaultTextStyle < otherStyle < shape lstStyle. The size is the
            # other way round: PowerPoint takes that of defaultTextStyle (#1142).
            base_s = copy.deepcopy(def_s)
            base_s.update(oth_s)
            if "sz" in def_s:
                base_s["sz"] = def_s["sz"]
            base_s.update(own_lst_s)

            # DrawingML default font size for otherStyle / regular shapes is 18.0 pt
            sz = base_s.get("sz", 18.0)
            font = base_s.get("font") or default_font
            color = base_s.get("color") or ("tx1" if not base_s.get("grad") else None)

            _inherit_direction(p.props, base_s)
            for k in (
                "algn",
                "marL",
                "indent",
                "defTabSz",
                "tabLst",
                "bu",
                "lnSpc",
                "spcBef",
                "spcAft",
            ):
                if k not in p.props and k in base_s:
                    p.props[k] = copy.deepcopy(base_s[k])
            _settle_bullet_color(p.props, base_s)

            for r in p.runs:
                if r.size is None:
                    r.size = r.size_inherited = sz
                    r.size_source = inherited_size_source(None, lvl)
                if r.font is None:
                    r.font = r.font_inherited = font
                elif r.font_inherited is not None:
                    # From the shape's style, which is not saved: left out only where the
                    # text falls back to the same font without it.
                    face = _theme_typeface(font, *theme_fonts)
                    same = "font" not in own_lst_s and _theme_typeface(r.font, *theme_fonts) == face
                    r.font_inherited = r.font if same else None
                _inherit_text_fill(r, base_s)
                if r.color is None and color:
                    r.color = color
                _inherit_cap(r, base_s)
                _inherit_spacing(r, base_s)
                if not r.bold and not r.bold_off and base_s.get("b"):
                    r.bold = True
                if not r.italic and base_s.get("i"):
                    r.italic = True

    def _parse_text_body(
        self,
        tx_body: ET.Element | None,
        default_color: str | None = None,
        default_font: str | None = None,
        rel_map: dict[str, Any] | None = None,
    ) -> TextBody:
        """Parse <p:txBody> into TextBody with paragraphs and runs."""
        if tx_body is None:
            return TextBody()

        body_pr = _get_child(tx_body, "bodyPr")
        insets = (7.2, 3.6, 7.2, 3.6)
        own_insets = (False, False, False, False)
        wrap = True
        anchor = "t"
        anchor_ctr = False
        autofit = "none"
        no_autofit = False

        font_scale = 1.0
        ln_spc_red = 0.0
        has_explicit_font_scale = False
        cols = 1
        col_gap = 0.0
        rtl_col = False
        warp: str | None = None
        warp_adj: dict[str, float] = {}
        says_no_warp = False
        has_explicit_cols = False
        from_wordart = False
        scene3d: dict[str, Any] | None = None
        vert: str | None = None
        body_rot: float | None = None
        upright: bool | None = None
        if body_pr is not None:
            l_ins = emu_to_pt(_get_attr(body_pr, "lIns"), default=7.2)
            t_ins = emu_to_pt(_get_attr(body_pr, "tIns"), default=3.6)
            r_ins = emu_to_pt(_get_attr(body_pr, "rIns"), default=7.2)
            b_ins = emu_to_pt(_get_attr(body_pr, "bIns"), default=3.6)
            insets = (l_ins, t_ins, r_ins, b_ins)
            own_insets = tuple(_get_attr(body_pr, a) is not None for a in _INSET_ATTRS)

            anchor_val = _get_attr(body_pr, "anchor")
            if anchor_val:
                if anchor_val in ("just", "dist"):
                    anchor = "ctr"
                elif anchor_val in ("t", "ctr", "b"):
                    anchor = anchor_val
                else:
                    anchor = anchor_val

            anchor_ctr_val = _get_attr(body_pr, "anchorCtr")
            if anchor_ctr_val in ("1", "true", "True"):
                anchor_ctr = True

            wrap_val = _get_attr(body_pr, "wrap")
            if wrap_val == "none":
                wrap = False

            vert_val = _get_attr(body_pr, "vert")
            if vert_val:
                vert = vert_val

            rot_val = safe_float(_get_attr(body_pr, "rot"), math.nan)
            if math.isfinite(rot_val):
                body_rot = rot_val / 60000.0

            upright_val = _get_attr(body_pr, "upright")
            if upright_val is not None:
                upright = upright_val in ("1", "true")

            num_col_attr = _get_attr(body_pr, "numCol")
            if num_col_attr:
                has_explicit_cols = True
                try:
                    num_col_val = int(num_col_attr)
                    if num_col_val > 1:
                        cols = num_col_val
                        spc_col_attr = _get_attr(body_pr, "spcCol")
                        if spc_col_attr:
                            col_gap = emu_to_pt(spc_col_attr, default=0.0)
                except ValueError:
                    logger.debug("Ignoring malformed text column count", exc_info=True)

            rtl_col_attr = _get_attr(body_pr, "rtlCol")
            if rtl_col_attr in ("1", "true", "True"):
                rtl_col = True

            from_wordart = _get_attr(body_pr, "fromWordArt") in ("1", "true", "True")

            warp_el = _get_child(body_pr, "prstTxWarp")
            if warp_el is not None:
                prst = _get_attr(warp_el, "prst")
                says_no_warp = prst == "textNoShape"
                if prst and not says_no_warp:
                    warp = prst
                    av_lst = _get_child(warp_el, "avLst")
                    for gd in _get_children(av_lst, "gd") if av_lst is not None else []:
                        name = _get_attr(gd, "name")
                        fmla = _get_attr(gd, "fmla") or ""
                        if name and fmla.startswith("val "):
                            warp_adj[name] = safe_float(fmla[4:], 0.0)

            norm_elem = _get_child(body_pr, "normAutofit")
            if norm_elem is not None:
                autofit = "norm"
                # The stored scale is the file's fitted state; no fontScale means 100%.
                # PowerPoint (and the original) only re-fit once the text is edited.
                has_explicit_font_scale = True
                fs_attr = _get_attr(norm_elem, "fontScale")
                if fs_attr:
                    fs_num = safe_float(fs_attr, float("nan"))
                    if math.isfinite(fs_num) and fs_num > 0:
                        font_scale = max(0.01, min(1.0, fs_num / 100000.0))
                        has_explicit_font_scale = True
                    else:
                        font_scale = 1.0
                ls_attr = _get_attr(norm_elem, "lnSpcReduction")
                if ls_attr:
                    ls_num = safe_float(ls_attr, 0.0)
                    ln_spc_red = max(0.0, min(1.0, ls_num / 100000.0))
            elif _get_child(body_pr, "spAutoFit") is not None:
                autofit = "shape"
            no_autofit = _get_child(body_pr, "noAutofit") is not None
            scene3d = self._parse_scene3d(body_pr, keep_flat=True)

        lst_style_elem = _get_child(tx_body, "lstStyle")
        lst_styles = (
            self._parse_style_levels(lst_style_elem, rel_map) if lst_style_elem is not None else {}
        )

        paragraphs: list[Paragraph] = []
        for p_elem in _get_children(tx_body, "p"):
            p = self._parse_paragraph(
                p_elem,
                default_color=default_color,
                default_font=default_font,
                rel_map=rel_map,
            )
            if lst_styles:
                lvl_style = lst_styles.get(p.level) or lst_styles.get(0) or {}
                if "rtl" in lvl_style:
                    p.props.setdefault("rtl", lvl_style["rtl"])
                for k in (
                    "algn",
                    "marL",
                    "indent",
                    "bu",
                    "buClr",
                    "lnSpc",
                    "spcBef",
                    "spcAft",
                ):
                    if k not in p.props and k in lvl_style:
                        p.props[k] = copy.deepcopy(lvl_style[k])
                for r in p.runs:
                    if r.size is None and "sz" in lvl_style:
                        r.size = lvl_style["sz"]
                    if r.font is None and "font" in lvl_style:
                        r.font = lvl_style["font"]
                    _inherit_text_fill(r, lvl_style)
                    _inherit_cap(r, lvl_style)
                    _inherit_spacing(r, lvl_style)
                    if not r.bold and not r.bold_off and lvl_style.get("b"):
                        r.bold = True
            paragraphs.append(p)

        return TextBody(
            paragraphs=paragraphs,
            insets=insets,
            own_insets=own_insets,
            wrap=wrap,
            anchor=anchor,
            anchor_ctr=anchor_ctr,
            autofit=autofit,
            no_autofit=no_autofit,
            font_scale=font_scale,
            ln_spc_reduction=ln_spc_red,
            has_explicit_font_scale=has_explicit_font_scale,
            cols=cols,
            col_gap=col_gap,
            rtl_col=rtl_col,
            has_explicit_cols=has_explicit_cols,
            warp=warp,
            warp_adj=warp_adj,
            says_no_warp=says_no_warp,
            from_wordart=from_wordart,
            scene3d=scene3d,
            vert=vert,
            body_rot=body_rot,
            upright=upright,
        )

    def _parse_paragraph(
        self,
        p_elem: ET.Element,
        default_color: str | None = None,
        default_font: str | None = None,
        rel_map: dict[str, Any] | None = None,
    ) -> Paragraph:
        """Parse <a:p> paragraph element."""
        p_pr = _get_child(p_elem, "pPr")
        level = 0
        algn_val = None
        bullet = BulletInfo(type="none")
        mar_l_val = None
        indent_val = None
        def_tab_val = None
        tab_lst = _tab_list(p_pr) if p_pr is not None else None
        ln_spc = None
        spc_bef = None
        spc_aft = None
        rtl_val: bool | None = None
        bu_color: str | None = None

        if p_pr is not None:
            lvl_val = _get_attr(p_pr, "lvl")
            if lvl_val:
                try:
                    level = int(lvl_val)
                except ValueError:
                    level = 0

            algn_val = _get_attr(p_pr, "algn")
            rtl_val = _direction(p_pr)

            mar_l_str = _get_attr(p_pr, "marL")
            if mar_l_str is not None:
                mar_l_val = emu_to_pt(mar_l_str)

            def_tab_str = _get_attr(p_pr, "defTabSz")
            if def_tab_str is not None:
                def_tab_val = emu_to_pt(def_tab_str)

            indent_str = _get_attr(p_pr, "indent")
            if indent_str is not None:
                indent_val = emu_to_pt(indent_str)

            def _parse_spacing(spc_elem: ET.Element | None) -> dict[str, float] | None:
                if spc_elem is None:
                    return None
                pct_elem = _get_child(spc_elem, "spcPct")
                if pct_elem is not None:
                    try:
                        return {"pct": float(_get_attr(pct_elem, "val", 0)) / 1000.0}
                    except (ValueError, TypeError):
                        return None
                pts_elem = _get_child(spc_elem, "spcPts")
                if pts_elem is not None:
                    try:
                        return {"pts": float(_get_attr(pts_elem, "val", 0)) / 100.0}
                    except (ValueError, TypeError):
                        return None
                return None

            ln_spc = _parse_spacing(_get_child(p_pr, "lnSpc"))
            spc_bef = _parse_spacing(_get_child(p_pr, "spcBef"))
            spc_aft = _parse_spacing(_get_child(p_pr, "spcAft"))

            bu_char = _get_child(p_pr, "buChar")
            bu_auto = _get_child(p_pr, "buAutoNum")
            if bu_char is not None:
                bullet = BulletInfo(type="char", char=_bullet_char(p_pr, bu_char))
            elif bu_auto is not None:
                scheme = _get_attr(bu_auto, "type") or "arabicPeriod"
                try:
                    start = int(_get_attr(bu_auto, "startAt") or 1)
                except (TypeError, ValueError):
                    start = 1
                bullet = BulletInfo(type="auto", char="1.", scheme=scheme, start=start)
            elif (bu_pic := self._picture_bullet(p_pr, rel_map)) is not None:
                bullet = BulletInfo(type="blip", pic=bu_pic)
            bu_color = self._bullet_color(p_pr)
            bullet.color = bu_color or None
            bullet.src = bullet_source(p_pr, bullet.type, bullet.char)

            p_def_r_pr = _get_child(p_pr, "defRPr")
            p_def_sz = None
            p_def_b = None
            p_def_i = None
            p_def_font = None
            p_def_color = None
            p_def_style: dict[str, Any] = {}
            if p_def_r_pr is not None:
                sz_attr = _get_attr(p_def_r_pr, "sz")
                if sz_attr:
                    try:
                        p_def_sz = round(float(sz_attr) / 100.0, 1)
                    except ValueError:
                        logger.debug("Ignoring malformed default font size", exc_info=True)
                b_attr = _get_attr(p_def_r_pr, "b")
                if b_attr in ("1", "true", "on"):
                    p_def_b = True
                i_attr = _get_attr(p_def_r_pr, "i")
                if i_attr in ("1", "true", "on"):
                    p_def_i = True
                latin_el = _get_child(p_def_r_pr, "latin")
                if latin_el is not None:
                    p_def_font = _get_attr(latin_el, "typeface")
                solid_fill = _get_child(p_def_r_pr, "solidFill")
                if solid_fill is not None:
                    p_def_color = self._extract_color(solid_fill)
                else:
                    p_def_grad = self._run_gradient(_get_child(p_def_r_pr, "gradFill"))
                    if p_def_grad is not None:
                        p_def_style["grad"] = p_def_grad
                p_def_cap = _get_attr(p_def_r_pr, "cap")
                if p_def_cap in ("all", "small", "none"):
                    p_def_style["cap"] = p_def_cap
                p_def_spc = _char_spacing(p_def_r_pr)
                if p_def_spc is not None:
                    p_def_style["spc"] = p_def_spc

        runs: list[Run] = []
        display_math_jc: str | None = None

        def _consume(child: ET.Element) -> None:
            nonlocal display_math_jc
            ltag = _local_tag(child.tag)
            if ltag == "r":
                runs.append(
                    self._parse_run(
                        child,
                        default_color=default_color,
                        default_font=default_font,
                        rel_map=rel_map,
                    )
                )
            elif ltag == "fld":
                fld_type = _get_attr(child, "type", "") or ""
                r = self._parse_run(
                    child,
                    default_color=default_color,
                    default_font=default_font,
                    rel_map=rel_map,
                )
                r.field = fld_type
                runs.append(r)
            elif ltag == "br":
                runs.append(
                    Run(text="\n", effects=read_effects(_get_child(child, "rPr"), RUN_EFFECTS))
                )
            elif ltag == "m":  # a14:m inline OMML math zone
                for zone in child:
                    math_run = self._parse_math_zone(
                        zone, default_color=default_color, rel_map=rel_map
                    )
                    if math_run is not None:
                        runs.append(math_run)
                        item = math_run.math
                        if item.display and display_math_jc is None:
                            display_math_jc = item.jc or "centerGroup"
            elif ltag == "AlternateContent":
                branch = mce.select_branch(child)
                if branch is not None:
                    for sub in branch:
                        _consume(sub)

        for child in p_elem:
            _consume(child)

        if display_math_jc is not None and not algn_val:
            algn_val = {"left": "l", "right": "r"}.get(display_math_jc, "ctr")

        if p_pr is not None and p_def_r_pr is not None:
            for r in runs:
                if r.size is None and p_def_sz is not None:
                    r.size = p_def_sz
                if r.font is None and p_def_font is not None:
                    r.font = p_def_font
                if r.color is None and p_def_color is not None:
                    r.color = p_def_color
                _inherit_text_fill(r, p_def_style)
                _inherit_cap(r, p_def_style)
                _inherit_spacing(r, p_def_style)
                if not r.bold and not r.bold_off and p_def_b:
                    r.bold = True
                if not r.italic and p_def_i:
                    r.italic = True

        props: dict[str, Any] = {}
        if algn_val:
            props["algn"] = algn_val
        if rtl_val is not None:
            props["rtl"] = rtl_val
        if mar_l_val is not None:
            props["marL"] = mar_l_val
        if indent_val is not None:
            props["indent"] = indent_val
        if def_tab_val is not None:
            props["defTabSz"] = def_tab_val
        if tab_lst is not None:
            props["tabLst"] = tab_lst
        if ln_spc:
            props["lnSpc"] = ln_spc
        if spc_bef:
            props["spcBef"] = spc_bef
        if spc_aft:
            props["spcAft"] = spc_aft
        if bullet and bullet.type != "none":
            props["bu"] = bullet.to_dict()
        elif p_pr is not None and _get_child(p_pr, "buNone") is not None:
            props["bu"] = {"t": "none"}  # said outright, so none is inherited (#1253)
        if bu_color is not None:
            props["buClr"] = bu_color  # until _settle_bullet_color knows the inherited ones

        end_props: dict[str, Any] = {}
        end_sz = _get_attr(_get_child(p_elem, "endParaRPr"), "sz")
        if end_sz:
            try:
                end_props["sz"] = round(float(end_sz) / 100.0, 1)
                if _get_attr(_get_child(p_elem, "endParaRPr"), "b") in ("0", "false", "off"):
                    end_props["bOff"] = True
            except ValueError:
                logger.debug("Ignoring malformed end-of-paragraph font size", exc_info=True)
        end_effects = read_effects(_get_child(p_elem, "endParaRPr"), RUN_EFFECTS)
        if end_effects:
            end_props["fx"] = end_effects
        if runs and _get_child(p_elem, "endParaRPr") is None:
            end_props["absent"] = True  # saved without one again (#1332)

        return Paragraph(
            level=level,
            props=props,
            runs=runs,
            end_props=end_props,
        )

    def _parse_math_zone(
        self,
        zone: ET.Element,
        default_color: str | None = None,
        rel_map: dict[str, Any] | None = None,
    ) -> Run | None:
        """Turn an <m:oMathPara>/<m:oMath> zone into a run carrying the parsed formula."""
        if _local_tag(zone.tag) not in ("oMathPara", "oMath"):
            return None
        item = parse_omml(zone)
        text = nodes_to_linear(item.nodes) or item.plain_text()
        if not text:
            return None
        # Formatting comes from the first DrawingML a:rPr inside a math run.
        proto = ET.Element("r")
        for el in zone.iter():
            if el.tag == f"{{{NS_A}}}rPr":
                proto.append(el)
                break
        run = self._parse_run(proto, default_color=default_color, rel_map=rel_map)
        run.text = text
        run.font = run.font or "Cambria Math"
        run.math = item
        return run

    def _run_gradient(self, grad_fill: ET.Element | None) -> dict[str, Any] | None:
        """Read an a:rPr a:gradFill into a run gradient, or None."""
        if grad_fill is None:
            return None
        stops: list[list[Any]] = []  # position, colour, opacity
        gs_lst = _get_child(grad_fill, "gsLst")
        for gs in _get_children(gs_lst, "gs") if gs_lst is not None else []:
            clr = self._extract_color(gs)
            if not clr:
                continue
            detail, alpha = self._extract_color_detail(gs)  # type: ignore[attr-defined]
            if clr.startswith("#") and detail:
                clr = detail  # with its lumMod, tint...; a theme slot keeps those by name
            pos = safe_float(_get_attr(gs, "pos", "0"), 0.0) / 100000.0
            stops.append([max(0.0, min(1.0, pos)), clr, alpha])
        if len(stops) < 2:
            return None
        stops.sort(key=lambda st: st[0])
        lin = _get_child(grad_fill, "lin")
        ang = safe_float(_get_attr(lin, "ang", "0"), 0.0) / 60000.0 if lin is not None else 90.0
        return {
            "stops": [stop[:2] for stop in stops],
            "ang": ang,
            **gradient_details(grad_fill, [stop[2] for stop in stops]),
        }

    def _run_outline(self, ln: ET.Element | None) -> dict[str, Any] | None:
        """Read an a:rPr a:ln with a solid fill, or with none, into a run outline."""
        if ln is None:
            return None
        width = safe_float(_get_attr(ln, "w", "9525"), 9525.0) / 12700.0
        outline: dict[str, Any] = {"w": round(width, 5)}  # to the EMU
        if _get_child(ln, "noFill") is not None:
            outline["none"] = True
        else:
            solid = _get_child(ln, "solidFill")
            clr = self._extract_color(solid) if solid is not None else None
            if not clr:
                return None
            outline["color"] = clr
            outline["alpha"] = self._extract_color_detail(solid)[1]  # type: ignore[attr-defined]
        outline["cap"] = _get_attr(ln, "cap")
        dash = _get_child(ln, "prstDash")
        outline["dash"] = _get_attr(dash, "val") if dash is not None else None
        outline["join"] = next(
            (name for name in OUTLINE_CHOICES["join"] if _get_child(ln, name) is not None), None
        )
        if outline["join"] == "miter":
            outline["lim"] = _get_attr(_get_child(ln, "miter"), "lim") or ""
        return outline_from_dict(outline)

    def _run_picture_fill(
        self, blip_fill: ET.Element | None, rel_map: dict[str, Any] | None
    ) -> dict[str, Any] | None:
        """An a:rPr a:blipFill (picture-filled text): its colours and the kept picture."""
        if blip_fill is None or not rel_map:
            return None
        blip = _get_child(blip_fill, "blip")
        r_id = _get_attr(blip, "embed") if blip is not None else None
        rel = rel_map.get(r_id) if r_id else None
        if rel is None or rel.is_external:
            return None
        # Slides, layouts and masters all sit one folder below ppt/.
        media_path = _resolve_path("ppt/slides/_.xml", rel.target)
        read_media = getattr(self, "_read_media_part", None)
        data = read_media(media_path) if read_media is not None else None
        grad = picture_text_gradient(data)
        if grad is not None:
            grad["pic"] = text_picture(blip_fill, media_path)
        return grad

    def _parse_run(
        self,
        r_elem: ET.Element,
        default_color: str | None = None,
        default_font: str | None = None,
        rel_map: dict[str, Any] | None = None,
    ) -> Run:
        """Parse <a:r> run element."""
        r_pr = _get_child(r_elem, "rPr")
        t_elem = _get_child(r_elem, "t")
        text = t_elem.text if (t_elem is not None and t_elem.text) else ""

        font: str | None = None
        font_ea: str | None = None
        font_cs = ""
        size: float | None = None
        color: str | None = None
        alpha = 1.0
        bold = bold_off = False
        italic = False
        underline = False
        u_style = ""
        u_cmpd = ""
        strike = False
        link: str | None = None
        baseline = 0
        shadow = False
        shadow_fx = None
        lang: str | None = None
        cap: str | None = None
        spc: float | None = None
        grad: dict[str, Any] | None = None
        outline: dict[str, Any] | None = None

        if r_pr is not None:
            lang = _get_attr(r_pr, "lang") or None
            cap_val = _get_attr(r_pr, "cap")
            if cap_val in ("all", "small", "none"):
                cap = cap_val
            spc = _char_spacing(r_pr)
            sz_val = _get_attr(r_pr, "sz")
            if sz_val:
                try:
                    size = round(float(sz_val) / 100.0, 1)
                except ValueError:
                    logger.debug("Ignoring malformed font size", exc_info=True)

            b_val = _get_attr(r_pr, "b")
            bold = b_val in ("1", "true", "on")
            bold_off = b_val in ("0", "false", "off")

            i_val = _get_attr(r_pr, "i")
            italic = i_val in ("1", "true", "on")

            u_val = _get_attr(r_pr, "u")
            underline = u_val not in (None, "none")
            if underline and u_val != "sng":
                u_style = str(u_val)
            u_ln = _get_child(r_pr, "uLn")
            cmpd_val = _get_attr(u_ln, "cmpd") if u_ln is not None else None
            if cmpd_val and cmpd_val != "sng":
                u_cmpd = cmpd_val

            strike_val = _get_attr(r_pr, "strike")
            strike = strike_val not in (None, "noStrike")

            base_val = _get_attr(r_pr, "baseline")
            if base_val:
                try:
                    baseline = int(float(base_val))
                except ValueError:
                    baseline = 0

            latin = _get_child(r_pr, "latin")
            if latin is not None:
                font = _get_attr(latin, "typeface")

            cs_el = _get_child(r_pr, "cs")
            if cs_el is not None:
                font_cs = _get_attr(cs_el, "typeface") or ""

            ea_el = _get_child(r_pr, "ea")
            if ea_el is not None:
                font_ea = _get_attr(ea_el, "typeface")

            solid_fill = _get_child(r_pr, "solidFill")
            if solid_fill is not None:
                color = self._extract_color(solid_fill)
                if color:
                    alpha = self._extract_color_detail(solid_fill)[1]  # type: ignore[attr-defined]
            else:
                grad = self._run_gradient(_get_child(r_pr, "gradFill"))
                if grad is None:
                    grad = self._run_picture_fill(_get_child(r_pr, "blipFill"), rel_map)
                if grad is not None:
                    color = grad_mid_color(grad)
            outline = self._run_outline(_get_child(r_pr, "ln"))

            eff_lst = _get_child(r_pr, "effectLst")
            if eff_lst is not None and _get_child(eff_lst, "outerShdw") is not None:
                shadow = True
                shadow_fx = self._parse_shadow(r_pr)  # type: ignore[attr-defined]

            hlink_elem = _get_child(r_pr, "hlinkClick")
            if hlink_elem is not None:
                r_id = ""
                for k, v in hlink_elem.attrib.items():
                    if _local_tag(k) in ("id", "link", "embed"):
                        r_id = v
                        break
                if r_id and rel_map and r_id in rel_map:
                    rel = rel_map[r_id]
                    link = rel.target
                elif not link:
                    link = _get_attr(hlink_elem, "action", "")
                if link:
                    color, alpha = "hlink", 1.0
                    underline = True

        if color is None and default_color:
            color = default_color
        cs_latin = font
        font_inherited = None
        if font is None and default_font:
            font = font_inherited = default_font

        return Run(
            text=text,
            font=font,
            font_inherited=font_inherited,
            font_ea=font_ea,
            font_cs=font_cs,
            cs_latin=cs_latin,
            size=size,
            color=color,
            alpha=alpha,
            bold=bold,
            bold_off=bold_off,
            italic=italic,
            underline=underline,
            u_style=u_style if underline else "",
            u_cmpd=u_cmpd if underline else "",
            strike=strike,
            link=link,
            baseline=baseline,
            shadow=shadow,
            shadow_fx=shadow_fx,
            lang=lang,
            cap=cap,
            spc=spc,
            grad=grad,
            outline=outline,
            effects=read_effects(r_pr, RUN_EFFECTS),
        )
