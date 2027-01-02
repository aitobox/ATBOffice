# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Qt-free DrawingML shape style resolution shared by the document readers.

Turns a shape's ``spPr`` and its ``style`` references (``a:lnRef``, ``a:fillRef``,
``a:effectRef``, ``a:fontRef``) into plain values: preset or custom geometry,
a :class:`DmlFill`, a :class:`DmlLine`, and a :class:`DmlEffect`.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from atboffice.drawing.dml import (
    DmlFill,
    MediaResolver,
    _pct,
    child,
    first_color,
    local_name,
    parse_cust_geom,
    parse_fill,
    parse_fill_element,
)
from atboffice.vfs import etree as ET

EMU_PER_PT = 12700.0

# Office theme line style list (a:lnStyleLst) widths in points, by lnRef idx.
THEME_LINE_WIDTHS_PT: dict[int, float] = {1: 0.75, 2: 2.0, 3: 3.0}

_DASHES = {
    "solid": "solid",
    "dot": "dot",
    "sysDot": "dot",
    "dash": "dash",
    "sysDash": "sysDash",
    "lgDash": "lgDash",
    "dashDot": "dashDot",
    "sysDashDot": "sysDashDot",
    "lgDashDot": "lgDashDot",
    "lgDashDotDot": "lgDashDotDot",
    "sysDashDotDot": "sysDashDotDot",
}


@dataclass
class DmlLine:
    """A resolved DrawingML outline; ``visible`` is false for ``noFill`` / no line."""

    visible: bool = False
    color: str = "#000000"
    alpha: float = 1.0
    width: float = 0.75  # points
    dash: str = "solid"  # solid, dot, dash, lgDash, dashDot, lgDashDot, lgDashDotDot, custom, ...
    custom_dash: list[float] | None = None
    cap: str = "flat"  # flat, rnd, sq
    join: str = "miter"  # miter, round, bevel
    # How long a corner may get, in line widths from its inner to its outer end (``a:miter``
    # ``lim``); None when the file states no miter.
    miter_limit: float | None = None
    cmpd: str = "sng"  # sng, dbl, thickThin, thinThick, tri
    head: dict[str, str] | None = None  # a:headEnd {"type", "w", "len"}; None = no arrow
    tail: dict[str, str] | None = None  # a:tailEnd


@dataclass
class DmlEffect:
    """Resolved DrawingML ``a:effectLst`` effects (shadows and glow)."""

    outer_shadow: dict[str, Any] | None = None
    inner_shadow: dict[str, Any] | None = None
    glow: dict[str, Any] | None = None


def style_ref(style: ET.Element | None, name: str) -> tuple[int, ET.Element | None]:
    """Return ``(idx, element)`` of a ``wps:style``/``p:style`` reference; idx -1 if absent."""
    ref = child(style, name)
    if ref is None:
        return -1, None
    try:
        return int(ref.get("idx", "0")), ref
    except ValueError:
        return 0, ref


def parse_shape_geometry(
    sp_pr: ET.Element | None,
) -> tuple[str, dict[str, Any], dict[str, list[dict]] | None]:
    """Return ``(preset, adjustments, custom_path)`` for a shape's ``spPr``.

    Defaults to ``"rect"``; a ``custGeom`` with evaluable points yields ``"custom"``.
    """
    geom, adj, custom = "rect", {}, None
    prst = child(sp_pr, "prstGeom")
    cust = child(sp_pr, "custGeom")
    if prst is not None:
        geom = prst.get("prst", "rect") or "rect"
        av = child(prst, "avLst")
        for gd in av if av is not None else []:
            fmla = (gd.get("fmla") or "").split()
            if len(fmla) == 2 and fmla[0] == "val":
                try:
                    adj[gd.get("name", "adj")] = float(fmla[1])
                except ValueError:
                    continue
    elif cust is not None:
        xf = child(sp_pr, "xfrm")
        ext = child(xf, "ext")
        w_emu = 0.0
        h_emu = 0.0
        if ext is not None:
            try:
                w_emu = float(ext.get("cx", "0") or "0")
                h_emu = float(ext.get("cy", "0") or "0")
            except ValueError:
                w_emu = h_emu = 0.0
        custom = parse_cust_geom(cust, w_emu=w_emu, h_emu=h_emu)
        geom = "custom" if custom else "rect"
    return geom, adj, custom


def resolve_shape_fill(
    sp_pr: ET.Element | None,
    style: ET.Element | None,
    theme: Mapping[str, str],
    group_fill: DmlFill | None = None,
    media_resolver: MediaResolver | None = None,
    theme_fmt: Mapping[str, Sequence[ET.Element]] | None = None,
) -> DmlFill:
    """Explicit ``spPr`` fill, else ``fillRef`` + theme ``fillStyleLst``/``bgFillStyleLst``."""
    fill = parse_fill(sp_pr, theme, group_fill, media_resolver=media_resolver)
    if fill is not None:
        return fill
    idx, ref = style_ref(style, "fillRef")
    ph_res = first_color(ref, theme) if idx > 0 else None
    if idx <= 0 or ph_res is None:
        return DmlFill(kind="none")
    if theme_fmt:
        th_el: ET.Element | None = None
        if idx >= 1001:
            bg_fills = theme_fmt.get("bgFills") or ()
            if idx - 1001 < len(bg_fills):
                th_el = bg_fills[idx - 1001]
        else:
            fills = theme_fmt.get("fills") or ()
            if idx - 1 < len(fills):
                th_el = fills[idx - 1]
        if th_el is not None:
            parsed = parse_fill_element(
                th_el, theme, group_fill=group_fill, ph_color=ph_res, media_resolver=media_resolver
            )
            if parsed is not None:
                return parsed
    return DmlFill(kind="solid", color=ph_res[0], alpha=ph_res[1])


def _apply_ln_element(
    line: DmlLine,
    ln: ET.Element,
    theme: Mapping[str, str],
    ph_color: tuple[str, float] | None = None,
) -> None:
    try:
        w = int(ln.get("w", "0") or "0")
    except ValueError:
        w = 0
    if w > 0:
        line.width = w / EMU_PER_PT
    cap = ln.get("cap")
    if cap in ("flat", "rnd", "sq"):
        line.cap = cap
    cmpd = ln.get("cmpd")
    if cmpd in ("sng", "dbl", "thickThin", "thinThick", "tri"):
        line.cmpd = cmpd

    for c in ln:
        name = local_name(c.tag)
        if name == "noFill":
            line.visible = False
        elif name in ("solidFill", "gradFill"):
            if name == "gradFill":
                gs = child(child(c, "gsLst"), "gs")
                res = first_color(gs, theme, ph_color)
            else:
                res = first_color(c, theme, ph_color)
            if res is not None:
                line.color, line.alpha, line.visible = res[0], res[1], True
        elif name == "prstDash":
            line.dash = _DASHES.get(c.get("val", "solid"), "solid")
        elif name == "custDash":
            dashes: list[float] = []
            for ds in c:
                if local_name(ds.tag) != "ds":
                    continue
                try:
                    d_val = float(ds.get("d", "0")) / 100000.0
                    sp_val = float(ds.get("sp", "0")) / 100000.0
                except ValueError:
                    continue
                if d_val > 0 or sp_val > 0:
                    dashes.extend([max(0.5, d_val), max(0.5, sp_val)])
            if dashes:
                line.custom_dash = dashes
                line.dash = "custom"
        elif name in ("round", "bevel", "miter"):
            line.join = name
            line.miter_limit = max(1.0, _pct(c, "lim", 8.0)) if name == "miter" else None
        elif name in ("headEnd", "tailEnd") and c.get("type", "none") != "none":
            end = {
                "type": c.get("type", "triangle"),
                "w": c.get("w", "med"),
                "len": c.get("len", "med"),
            }
            setattr(line, "head" if name == "headEnd" else "tail", end)


def resolve_shape_line(
    sp_pr: ET.Element | None,
    style: ET.Element | None,
    theme: Mapping[str, str],
    theme_fmt: Mapping[str, Sequence[ET.Element]] | None = None,
) -> DmlLine:
    """Outline from ``a:ln`` with ``lnRef`` + ``lnStyleLst`` fallback."""
    idx, ref = style_ref(style, "lnRef")
    ref_color = first_color(ref, theme) if idx > 0 else None
    line = DmlLine(
        visible=ref_color is not None,
        color=ref_color[0] if ref_color else "#000000",
        alpha=ref_color[1] if ref_color else 1.0,
        width=THEME_LINE_WIDTHS_PT.get(idx, 0.75),
    )
    if idx > 0 and theme_fmt:
        lines = theme_fmt.get("lines") or ()
        if idx - 1 < len(lines):
            _apply_ln_element(line, lines[idx - 1], theme, ph_color=ref_color)
    ln = child(sp_pr, "ln")
    if ln is not None:
        _apply_ln_element(line, ln, theme, ph_color=ref_color)
    return line


def parse_effect_lst(
    sp_pr: ET.Element | None,
    theme: Mapping[str, str],
    style: ET.Element | None = None,
    theme_fmt: Mapping[str, Sequence[ET.Element]] | None = None,
) -> DmlEffect | None:
    """Parse ``a:effectLst`` (``outerShdw``, ``innerShdw``, ``glow``) from ``spPr`` or theme."""
    eff_lst = child(sp_pr, "effectLst")
    ph_color: tuple[str, float] | None = None
    if eff_lst is None and style is not None and theme_fmt:
        idx, ref = style_ref(style, "effectRef")
        if idx > 0:
            ph_color = first_color(ref, theme)
            effects = theme_fmt.get("effects") or ()
            if idx - 1 < len(effects):
                eff_lst = child(effects[idx - 1], "effectLst")
    if eff_lst is None:
        return None

    outer_shadow: dict[str, Any] | None = None
    inner_shadow: dict[str, Any] | None = None
    glow: dict[str, Any] | None = None

    outer_el = child(eff_lst, "outerShdw")
    if outer_el is not None:
        res = first_color(outer_el, theme, ph_color) or ("#000000", 0.35)
        try:
            outer_shadow = {
                "blur": float(outer_el.get("blurRad", "0") or "0") / EMU_PER_PT,
                "dist": float(outer_el.get("dist", "0") or "0") / EMU_PER_PT,
                "angle": float(outer_el.get("dir", "0") or "0") / 60000.0,
                "color": res[0],
                "alpha": res[1],
            }
        except ValueError:
            outer_shadow = None

    inner_el = child(eff_lst, "innerShdw")
    if inner_el is not None:
        res = first_color(inner_el, theme, ph_color) or ("#000000", 0.35)
        try:
            inner_shadow = {
                "blur": float(inner_el.get("blurRad", "0") or "0") / EMU_PER_PT,
                "dist": float(inner_el.get("dist", "0") or "0") / EMU_PER_PT,
                "angle": float(inner_el.get("dir", "0") or "0") / 60000.0,
                "color": res[0],
                "alpha": res[1],
            }
        except ValueError:
            inner_shadow = None

    glow_el = child(eff_lst, "glow")
    if glow_el is not None:
        res = first_color(glow_el, theme, ph_color) or ("#FFC000", 0.6)
        try:
            glow = {
                "rad": float(glow_el.get("rad", "0") or "0") / EMU_PER_PT,
                "color": res[0],
                "alpha": res[1],
            }
        except ValueError:
            glow = None

    if outer_shadow is None and inner_shadow is None and glow is None:
        return None
    return DmlEffect(outer_shadow=outer_shadow, inner_shadow=inner_shadow, glow=glow)


#: Where the ``algn`` of a shadow is in its box, from the middle and in parts of its size.
_ALIGNED = {"l": -0.5, "r": 0.5, "t": -0.5, "b": 0.5}


def cast_shadow(sp_pr: ET.Element | None) -> dict[str, Any] | None:
    """How ``a:outerShdw`` of ``spPr`` itself scales and slants the shape, None if not (#1385).

    ``matrix`` and ``origin`` are as the shape painter of Quire takes them (#1325).
    """
    el = child(child(sp_pr, "effectLst"), "outerShdw")
    if el is None:
        return None
    sx, sy = _pct(el, "sx", 1.0), _pct(el, "sy", 1.0)
    slants = []
    for name in ("kx", "ky"):
        try:
            angle = float(el.get(name, "0")) / 60000.0
        except ValueError:
            angle = 0.0
        slants.append(math.tan(math.radians(angle)) if abs(angle) < 90.0 else 0.0)
    if (sx, sy, *slants) == (1.0, 1.0, 0.0, 0.0):
        return None
    algn = el.get("algn") or "b"
    across = next((_ALIGNED[c] for c in algn if c in "lr"), 0.0) if algn != "ctr" else 0.0
    down = next((_ALIGNED[c] for c in algn if c in "tb"), 0.0) if algn != "ctr" else 0.0
    return {"matrix": (sx, slants[0], slants[1], sy, 0.0, 0.0), "origin": (across, down)}


def font_ref_color(style: ET.Element | None, theme: Mapping[str, str]) -> str | None:
    """Return the ``fontRef`` text color of a shape style, if any."""
    res = first_color(style_ref(style, "fontRef")[1], theme)
    return res[0] if res else None
