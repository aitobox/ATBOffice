# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""WordprocessingML shape parsing: ``wps:wsp`` shapes, ``wpg:wgp`` groups, VML frames.

Builds :class:`ShapeItem` objects (geometry, fill, outline, text box story) for
``DocxReader``. Colors resolve against the document theme; fills and outlines use
the shared Qt-free helpers in ``atboffice.drawing``.
"""

from __future__ import annotations

import logging
import math
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from atboffice.drawing.dml import (
    DmlFill,
    MediaResolver,
    child,
    first_color,
    local_attr,
    local_name,
    parse_fill,
    theme_map,
)
from atboffice.drawing.scene3d import with_isometric_turn
from atboffice.drawing.scene3d_xml import parse_scene3d
from atboffice.drawing.shape_style import (
    DmlLine,
    font_ref_color,
    parse_effect_lst,
    parse_shape_geometry,
    resolve_shape_fill,
    resolve_shape_line,
)
from atboffice.modules.writer.io import vml_geometry
from atboffice.modules.writer.io.vml_style import (
    VML_DASH_TO_DML,
    vml_arrowhead,
    vml_polyline_points,
    vml_rotation_deg,
)
from atboffice.modules.writer.io.vml_textpath import parse_textpath_fit, preset_code
from atboffice.modules.writer.layout.shape_text import NO_TEXT_KEY
from atboffice.modules.writer.models.document import Paragraph, Story, TextItem
from atboffice.modules.writer.models.drawing import (
    ChartItem,
    LinkedTextBoxChain,
    ShapeChild,
    ShapeItem,
)
from atboffice.modules.writer.models.properties import RunProperties
from atboffice.vfs import etree as ET

EMU_PER_PT = 12700.0
DEFAULT_INSETS = (7.2, 3.6, 7.2, 3.6)

logger = logging.getLogger(__name__)

# Blocks collector: (container element, out list) -> None. Supplied by DocxReader.
CollectBlocks = Callable[[ET.Element, list[Any]], None]
# Picture resolver: (pic element) -> word/ part path ("" if none). Supplied by DocxReader.
ResolveBlip = Callable[[ET.Element], str]
# Graphic frame resolver: (graphicFrame element, width, height) -> chart or diagram item, None
# when it cannot be shown. Supplied by DocxReader.
ResolveFrame = Callable[[ET.Element, float, float], "ShapeItem | ChartItem | None"]


def load_theme_colors(theme_xml: bytes | None) -> dict[str, str]:
    """Theme slot -> ``#RRGGBB`` map from a theme part (Office defaults when missing)."""
    from atboffice.modules.spreadsheet.models.color_utils import parse_theme_xml

    parsed = parse_theme_xml(theme_xml or b"")
    return theme_map(parsed.get("colors"))


def load_theme_fmt(theme_xml: bytes | None) -> dict[str, list[ET.Element]]:
    """Theme ``fmtScheme`` element lists (``fills``, ``bgFills``, ``lines``, ``effects``)."""
    from atboffice.modules.spreadsheet.models.color_utils import parse_theme_xml

    parsed = parse_theme_xml(theme_xml or b"")
    return parsed.get("fmt_scheme") or {"fills": [], "bgFills": [], "lines": [], "effects": []}


@dataclass
class Xfrm:
    x: float = 0.0
    y: float = 0.0
    w: float = 0.0
    h: float = 0.0
    ch_x: float = 0.0
    ch_y: float = 0.0
    ch_w: float = 0.0
    ch_h: float = 0.0
    flip_h: bool = False
    flip_v: bool = False
    rot: float = 0.0


def _num(el: ET.Element | None, attr: str) -> float:
    if el is None:
        return 0.0
    try:
        return float(el.get(attr, "0") or "0")
    except ValueError:
        return 0.0


def parse_xfrm(sp_pr: ET.Element | None) -> Xfrm | None:
    """Read ``a:xfrm`` (offsets/extents in points); ``None`` when absent."""
    xf = child(sp_pr, "xfrm")
    if xf is None:
        return None
    off, ext = child(xf, "off"), child(xf, "ext")
    ch_off, ch_ext = child(xf, "chOff"), child(xf, "chExt")
    return Xfrm(
        x=_num(off, "x") / EMU_PER_PT,
        y=_num(off, "y") / EMU_PER_PT,
        w=_num(ext, "cx") / EMU_PER_PT,
        h=_num(ext, "cy") / EMU_PER_PT,
        ch_x=_num(ch_off, "x") / EMU_PER_PT,
        ch_y=_num(ch_off, "y") / EMU_PER_PT,
        ch_w=_num(ch_ext, "cx") / EMU_PER_PT,
        ch_h=_num(ch_ext, "cy") / EMU_PER_PT,
        flip_h=xf.get("flipH") in ("1", "true"),
        flip_v=xf.get("flipV") in ("1", "true"),
        rot=_num(xf, "rot") / 60000.0,
    )


def _body_insets(body_pr: ET.Element | None) -> tuple[float, float, float, float]:
    if body_pr is None:
        return DEFAULT_INSETS
    vals = []
    for attr, default in zip(("lIns", "tIns", "rIns", "bIns"), DEFAULT_INSETS):
        raw = body_pr.get(attr)
        try:
            vals.append(float(raw) / EMU_PER_PT if raw is not None else default)
        except ValueError:
            vals.append(default)
    return vals[0], vals[1], vals[2], vals[3]


def _text_story(txbx: ET.Element | None, collect: CollectBlocks) -> Story | None:
    content = child(txbx, "txbxContent")
    if content is None:
        return None
    blocks: list[Any] = []
    collect(content, blocks)
    return Story(kind="textbox", blocks=blocks)


def _parse_wsp_chain(wsp: ET.Element) -> LinkedTextBoxChain | None:
    """Parse ``wps:txbx/@id`` or ``wps:linkedTxbx/@id,@seq`` into ``LinkedTextBoxChain``."""
    txbx = child(wsp, "txbx")
    if txbx is not None and txbx.get("id"):
        return LinkedTextBoxChain(chain_id=str(txbx.get("id")), seq=0)
    linked = child(wsp, "linkedTxbx")
    if linked is not None and linked.get("id"):
        try:
            seq = int(linked.get("seq", "0") or "0")
        except ValueError:
            seq = 0
        return LinkedTextBoxChain(chain_id=str(linked.get("id")), seq=seq)
    return None


def parse_wsp(
    wsp: ET.Element,
    width: float,
    height: float,
    theme: Mapping[str, str],
    collect: CollectBlocks,
    group_fill: DmlFill | None = None,
    media_resolver: MediaResolver | None = None,
    theme_fmt: Mapping[str, list[ET.Element]] | None = None,
) -> ShapeItem:
    """Parse a ``wps:wsp`` into a :class:`ShapeItem` sized ``width`` x ``height`` points."""
    sp_pr = child(wsp, "spPr")
    style = child(wsp, "style")
    geom, adj, custom = parse_shape_geometry(sp_pr)
    xf = parse_xfrm(sp_pr)
    body_pr = child(wsp, "bodyPr")
    c_nv_pr = child(wsp, "cNvPr")
    text_dir = (body_pr.get("vert", "horz") if body_pr is not None else "horz") or "horz"
    eff = parse_effect_lst(sp_pr, theme, style=style, theme_fmt=theme_fmt)
    raw_data: dict[str, Any] = {}
    if eff is not None:
        if eff.outer_shadow is not None:
            raw_data["shadow"] = eff.outer_shadow
        if eff.glow is not None:
            raw_data["glow"] = eff.glow
        if eff.inner_shadow is not None:
            raw_data["inner_shadow"] = eff.inner_shadow
    solid = parse_solid(sp_pr, theme)
    if solid is not None:
        raw_data["scene3d"] = solid
    c_nv_sp_pr = child(wsp, "cNvSpPr")
    is_text_box = c_nv_sp_pr is not None and c_nv_sp_pr.get("txBox") in ("1", "true")
    if is_text_box and child(wsp, "txbx") is None and child(wsp, "linkedTxbx") is None:
        raw_data[NO_TEXT_KEY] = True
    warp = _body_warp(body_pr)
    if warp is not None:
        raw_data["dml_text_warp"] = warp
    return ShapeItem(
        name=(c_nv_pr.get("name", "") if c_nv_pr is not None else ""),
        width=width,
        height=height,
        rotation=xf.rot if xf else 0.0,
        geometry=geom,
        adjustments=adj,
        custom_path=custom,
        fill=resolve_shape_fill(
            sp_pr,
            style,
            theme,
            group_fill,
            media_resolver=media_resolver,
            theme_fmt=theme_fmt,
        ),
        line=resolve_shape_line(sp_pr, style, theme, theme_fmt=theme_fmt),
        flip_h=bool(xf and xf.flip_h),
        flip_v=bool(xf and xf.flip_v),
        story=_text_story(child(wsp, "txbx"), collect),
        insets=_body_insets(body_pr),
        v_anchor=(body_pr.get("anchor", "t") if body_pr is not None else "t") or "t",
        text_color=font_ref_color(style, theme),
        text_wrap=(body_pr.get("wrap", "square") if body_pr is not None else "square") or "square",
        autofit=_body_autofit(body_pr),
        text_dir=text_dir,
        chain=_parse_wsp_chain(wsp),
        raw_data=raw_data,
    )


def parse_solid(sp_pr: ET.Element | None, theme: Mapping[str, str]) -> dict[str, Any] | None:
    """The 3-D look of a shape (``a:scene3d`` and ``a:sp3d``, #1269); None for a flat one."""

    def color_of(el: ET.Element) -> str | None:
        found = first_color(el, theme)
        return found[0] if found is not None else None

    solid = parse_scene3d(sp_pr, color_of, keep_contour=True)
    if solid is None:
        return None
    del solid["xml"]  # the drawing is saved from its own markup
    zoom = _num(child(child(sp_pr, "scene3d"), "camera"), "zoom") / 100000.0
    if zoom > 0.0:
        solid["zoom"] = zoom
    return with_isometric_turn(solid)


def _body_warp(body_pr: ET.Element | None) -> dict[str, Any] | None:
    """The preset and the guides of ``a:prstTxWarp`` (#1247); None for text that is not bent."""
    el = child(body_pr, "prstTxWarp")
    preset = (el.get("prst") or "textNoShape") if el is not None else "textNoShape"
    if preset == "textNoShape":
        return None
    guides: dict[str, float] = {}
    av_lst = child(el, "avLst")
    for gd in av_lst if av_lst is not None else ():
        try:
            value = float((gd.get("fmla") or "").removeprefix("val "))
            if math.isfinite(value):
                guides[gd.get("name", "")] = value
        except ValueError:
            logger.debug("Ignoring a text warp guide that is not a value", exc_info=True)
    return {"preset": preset, "guides": guides}


def _body_autofit(body_pr: ET.Element | None) -> str:
    """Return ``"shape"`` for ``a:spAutoFit``, ``"norm"`` for ``a:normAutofit``, else ``"none"``."""
    if body_pr is None:
        return "none"
    if child(body_pr, "spAutoFit") is not None:
        return "shape"
    if child(body_pr, "normAutofit") is not None:
        return "norm"
    return "none"


def _parse_pic_child(
    pic: ET.Element, width: float, height: float, resolve: ResolveBlip
) -> ShapeItem:
    sp_pr = child(pic, "spPr")
    geom, adj, custom = parse_shape_geometry(sp_pr)
    xf = parse_xfrm(sp_pr)
    return ShapeItem(
        width=width,
        height=height,
        rotation=xf.rot if xf else 0.0,
        geometry=geom,
        adjustments=adj,
        custom_path=custom,
        fill=DmlFill(kind="none"),
        line=DmlLine(),
        image_part=resolve(pic),
    )


def parse_group(
    grp: ET.Element,
    width: float,
    height: float,
    theme: Mapping[str, str],
    collect: CollectBlocks,
    resolve: ResolveBlip,
    group_fill: DmlFill | None = None,
    media_resolver: MediaResolver | None = None,
    theme_fmt: Mapping[str, list[ET.Element]] | None = None,
    resolve_frame: ResolveFrame | None = None,
) -> ShapeItem:
    """Parse ``wpg:wgp`` / ``wpg:grpSp`` / ``wpc:wpc`` into a group :class:`ShapeItem`.

    Children are mapped from the group's child coordinate space (``chOff``/``chExt``)
    into its ``width`` x ``height`` box.
    """
    grp_sp_pr = child(grp, "grpSpPr")
    xf = parse_xfrm(grp_sp_pr)
    own_fill = parse_fill(grp_sp_pr, theme, group_fill, media_resolver=media_resolver)
    fill_ctx = own_fill if own_fill is not None else group_fill
    ch_x = xf.ch_x if xf else 0.0
    ch_y = xf.ch_y if xf else 0.0
    sx = width / xf.ch_w if xf and xf.ch_w > 0 else 1.0
    sy = height / xf.ch_h if xf and xf.ch_h > 0 else 1.0

    group = ShapeItem(
        width=width,
        height=height,
        rotation=xf.rot if xf else 0.0,
        fill=DmlFill(kind="none"),
        line=DmlLine(),
        flip_h=bool(xf and xf.flip_h),
        flip_v=bool(xf and xf.flip_v),
    )
    effects = parse_effect_lst(grp_sp_pr, theme, theme_fmt=theme_fmt)
    if effects is not None:  # those of the group as a whole (#1298)
        if effects.outer_shadow is not None:
            group.raw_data["shadow"] = effects.outer_shadow
        if effects.glow is not None:
            group.raw_data["glow"] = effects.glow
    if local_name(grp.tag) == "wpc":
        bg = child(grp, "bg")
        bg_fill = parse_fill(bg, theme, media_resolver=media_resolver) if bg is not None else None
        if bg_fill is not None:
            group.fill = bg_fill

    for c in grp:
        name = local_name(c.tag)
        if name not in ("wsp", "pic", "grpSp", "wgp", "cxnSp", "graphicFrame"):
            continue
        if name == "graphicFrame":
            cx = parse_xfrm(c)  # a frame holds its xfrm itself (#1223)
        else:
            cx = parse_xfrm(child(c, "grpSpPr" if name in ("grpSp", "wgp") else "spPr"))
        if cx is None:
            continue
        cw, chh = cx.w * sx, cx.h * sy
        item: ShapeItem | ChartItem
        if name == "graphicFrame":
            framed = resolve_frame(c, cw, chh) if resolve_frame is not None else None
            if framed is None:
                continue
            item = framed
        elif name in ("grpSp", "wgp"):
            item = parse_group(
                c,
                cw,
                chh,
                theme,
                collect,
                resolve,
                fill_ctx,
                media_resolver=media_resolver,
                theme_fmt=theme_fmt,
                resolve_frame=resolve_frame,
            )
        elif name == "pic":
            item = _parse_pic_child(c, cw, chh, resolve)
        else:
            item = parse_wsp(
                c,
                cw,
                chh,
                theme,
                collect,
                fill_ctx,
                media_resolver=media_resolver,
                theme_fmt=theme_fmt,
            )
            if name == "cxnSp":
                item.fill = DmlFill(kind="none")
        _read_identity(c, item)
        group.children.append(ShapeChild(item=item, x=(cx.x - ch_x) * sx, y=(cx.y - ch_y) * sy))
    return group


def _read_identity(member: ET.Element, item: ShapeItem | ChartItem) -> None:
    """Name and visibility of a group member, from its ``cNvPr`` (#871)."""
    holder = child(member, "nvPicPr") if local_name(member.tag) == "pic" else member
    c_nv_pr = child(holder, "cNvPr")
    if c_nv_pr is not None:
        item.name = c_nv_pr.get("name", "") or item.name
        item.hidden = c_nv_pr.get("hidden") in ("1", "true")


# ---------------------------------------------------------------------------
# VML
# ---------------------------------------------------------------------------

_VML_GEOMETRY = {
    "rect": "rect",
    "roundrect": "roundRect",
    "oval": "ellipse",
    "line": "line",
    "polyline": "custom",
    "shape": "rect",
    "group": "rect",
}
_VML_SPT_TO_GEOM = {
    "1": "rect",
    "2": "roundRect",
    "3": "ellipse",
    "5": "triangle",
    "20": "line",
    "32": "line",
    "75": "rect",
    "202": "rect",
}
_VML_COLOR_RE = re.compile(r"#([0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b")
_VML_PATH_TOKEN_RE = re.compile(r"([a-zA-Z]+|-?\d+(?:\.\d+)?)")
_VML_NAMED = {
    "black": "#000000",
    "white": "#FFFFFF",
    "red": "#FF0000",
    "green": "#008000",
    "blue": "#0000FF",
    "yellow": "#FFFF00",
    "gray": "#808080",
    "silver": "#C0C0C0",
    "navy": "#000080",
    "maroon": "#800000",
    "purple": "#800080",
    "teal": "#008080",
    "lime": "#00FF00",
    "aqua": "#00FFFF",
    "fuchsia": "#FF00FF",
    "olive": "#808000",
}


def vml_color(raw: str | None) -> str | None:
    """Parse a VML color (``#d99594 [1941]``, ``#abc``, ``red``) to ``#RRGGBB``."""
    if not raw:
        return None
    m = _VML_COLOR_RE.search(raw)
    if m:
        hx = m.group(1)
        if len(hx) == 3:
            hx = "".join(ch * 2 for ch in hx)
        return f"#{hx.upper()}"
    return _VML_NAMED.get(raw.strip().split()[0].lower())


def _vml_length_pt(raw: str | None, default: float) -> float:
    if not raw:
        return default
    raw = raw.strip()
    units = {
        "emu": 1 / EMU_PER_PT,
        "pt": 1.0,
        "in": 72.0,
        "px": 0.75,
        "cm": 72.0 / 2.54,
        "mm": 72.0 / 25.4,
    }
    for unit, scale in units.items():
        if raw.endswith(unit):
            try:
                return float(raw[: -len(unit)]) * scale
            except ValueError:
                return default
    try:  # bare numbers are EMU for strokeweight
        return float(raw) / EMU_PER_PT
    except ValueError:
        return default


def _vml_inset(raw: str | None) -> tuple[float, float, float, float]:
    if not raw:
        return DEFAULT_INSETS
    parts = [p.strip() for p in raw.split(",")]
    vals = list(DEFAULT_INSETS)
    for i, p in enumerate(parts[:4]):
        if p:
            vals[i] = _vml_length_pt(p, vals[i])
    return vals[0], vals[1], vals[2], vals[3]


def _vml_opacity(raw: str | None) -> float:
    """Parse VML opacity (``0.5``, ``50%``, ``32768f``) into ``0.0..1.0``."""
    if not raw:
        return 1.0
    s = raw.strip().lower()
    try:
        if s.endswith("%"):
            return max(0.0, min(1.0, float(s[:-1]) / 100.0))
        if s.endswith("f"):
            return max(0.0, min(1.0, float(s[:-1]) / 65536.0))
        val = float(s)
        return max(0.0, min(1.0, val / 100.0 if val > 1.0 else val))
    except ValueError:
        return 1.0


def _vml_offset(raw: str | None) -> tuple[float, float]:
    """A shadow offset in points; VML's default is 2 points each way."""
    parts = [p.strip() for p in (raw or "2pt,2pt").split(",")]
    dx = _vml_length_pt(parts[0] or None, 2.0)
    dy = _vml_length_pt(parts[1] if len(parts) > 1 and parts[1] else None, 2.0)
    return dx, dy


def _vml_numbers(raw: str | None, defaults: tuple[float, ...]) -> tuple[float, ...]:
    """Comma separated fractions, ``f`` ones in 65536ths; one left out has its default."""
    out = list(defaults)
    for i, part in enumerate((raw or "").split(",")[: len(out)]):
        text = part.strip().lower()
        try:
            value = float(text[:-1]) / 65536.0 if text.endswith("f") else float(text or out[i])
        except ValueError:
            logger.debug("Ignoring a malformed VML number", exc_info=True)
            continue
        if math.isfinite(value):
            out[i] = value
    return tuple(out)


_NO_TRANSFORM = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def _vml_shadow(el: ET.Element, attr: Any, bases: Mapping[str, str]) -> dict[str, Any] | None:
    """A ``v:shadow`` as a drop-shadow spec (offset in points, angle in degrees).

    A cast shadow (``type="perspective"``) also has its ``matrix`` and ``origin``, and a
    double or embossed one a ``second`` shadow (#1325). ``bases`` are the colours that its
    own can be derived from.
    """
    if (attr(el, "on") or "f").lower() not in ("t", "true"):
        return None
    dx, dy = _vml_offset(attr(el, "offset"))
    alpha = _vml_opacity(attr(el, "opacity")) if attr(el, "opacity") else 1.0
    color = _vml_color_expr(attr(el, "color"), bases=bases) or "#808080"
    spec: dict[str, Any] = {
        "color": color,
        "alpha": alpha,
        "blur": 0.0,
        "dist": math.hypot(dx, dy),
        "angle": math.degrees(math.atan2(dy, dx)),
    }
    kind = (attr(el, "type") or "").lower()
    if kind == "perspective":
        matrix = _vml_numbers(attr(el, "matrix"), _NO_TRANSFORM)
        if matrix != _NO_TRANSFORM:
            spec["matrix"] = matrix
            spec["origin"] = _vml_numbers(attr(el, "origin"), (0.0, 0.0))
    elif kind == "emboss" or (kind == "double" and attr(el, "offset2")):
        # The light of an embossed shape comes from the side opposite to its shadow.
        offset = (-dx, -dy) if kind == "emboss" else _vml_offset(attr(el, "offset2"))
        second = _vml_color_expr(attr(el, "color2"), bases={**bases, "shadow": color})
        spec["second"] = {"color": second or "#CBCBCB", "offset": offset}
    return spec


def _parse_vml_css(style_str: str | None) -> dict[str, str]:
    out: dict[str, str] = {}
    if not style_str:
        return out
    for part in style_str.split(";"):
        if ":" not in part:
            continue
        k, v = part.split(":", 1)
        out[k.strip().lower()] = v.strip()
    return out


def _parse_vml_pair(raw: str | None, default: tuple[float, float]) -> tuple[float, float]:
    """The two numbers of ``raw``; one left out, as in "9201" or ",100", is the default's."""
    if not raw:
        return default
    parts = [p.strip() for p in raw.split(",")] if "," in raw else raw.split()
    parts = (parts + ["", ""])[:2]
    return (
        _vml_length_pt(parts[0], default[0])
        if any(parts[0].endswith(u) for u in ("pt", "in", "px", "cm", "mm", "emu"))
        else _safe_float(parts[0], default[0]),
        _vml_length_pt(parts[1], default[1])
        if any(parts[1].endswith(u) for u in ("pt", "in", "px", "cm", "mm", "emu"))
        else _safe_float(parts[1], default[1]),
    )


def _safe_float(raw: str | None, default: float = 0.0) -> float:
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _parse_vml_path(
    path_str: str,
    coord_w: float,
    coord_h: float,
    results: list[float] | None = None,
    adj: list[float] | None = None,
) -> dict[str, Any] | None:
    """Convert a VML ``path`` / ``v:path/@v`` command string into DrawingML ``custom_path``.

    ``results`` are those of the formulas (``@0``) and ``adj`` the adjustments (``#0``).
    """
    whole = vml_geometry.parse_path(path_str or "", (coord_w, coord_h), results or [], adj or [])
    if whole is not None:
        return whole
    # What can be made of a path with other commands.
    tokens = _VML_PATH_TOKEN_RE.findall(path_str or "")
    if not tokens:
        return None
    cmds: list[list[Any]] = []
    i = 0
    cx = cy = 0.0

    def take(n: int) -> list[float] | None:
        nonlocal i
        if i + n > len(tokens):
            return None
        vals: list[float] = []
        for k in range(n):
            try:
                vals.append(float(tokens[i + k]))
            except ValueError:
                return None
        i += n
        return vals

    while i < len(tokens):
        tok = tokens[i]
        if not tok[0].isalpha():
            i += 1
            continue
        i += 1
        cmd = tok.lower()
        if cmd == "m":
            pts = take(2)
            if pts:
                cx, cy = pts
                cmds.append(["M", cx, cy])
        elif cmd == "l":
            while i + 1 < len(tokens) and not tokens[i][0].isalpha():
                pts = take(2)
                if not pts:
                    break
                cx, cy = pts
                cmds.append(["L", cx, cy])
        elif cmd == "r":
            while i + 1 < len(tokens) and not tokens[i][0].isalpha():
                pts = take(2)
                if not pts:
                    break
                cx += pts[0]
                cy += pts[1]
                cmds.append(["L", cx, cy])
        elif cmd == "c":
            while i + 5 < len(tokens) and not tokens[i][0].isalpha():
                pts = take(6)
                if not pts:
                    break
                cx, cy = pts[4], pts[5]
                cmds.append(["C", pts[0], pts[1], pts[2], pts[3], cx, cy])
        elif cmd == "x":
            cmds.append(["Z"])
        elif cmd == "e":
            break
    if not cmds:
        return None
    return {"paths": [{"w": max(1.0, coord_w), "h": max(1.0, coord_h), "cmds": cmds}]}


def _parse_vml_polyline_path(points_str: str) -> tuple[float, float, dict[str, Any]] | None:
    """Parse ``v:polyline/@points`` into ``(width, height, custom_path)``."""
    coords = vml_polyline_points(points_str)
    if not coords:
        return None
    xs = [c[0] for c in coords]
    ys = [c[1] for c in coords]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    w = max(1.0, max_x - min_x)
    h = max(1.0, max_y - min_y)
    cmds: list[list[Any]] = [["M", coords[0][0] - min_x, coords[0][1] - min_y]]
    for px, py in coords[1:]:
        cmds.append(["L", px - min_x, py - min_y])
    return w, h, {"paths": [{"w": w, "h": h, "cmds": cmds}]}


def is_vml_shape(shape: ET.Element) -> bool:
    """True for a VML shape that should paint as a :class:`ShapeItem` (not an image)."""
    tag = local_name(shape.tag)
    if tag not in _VML_GEOMETRY:
        return False
    if tag == "group":
        return True
    images = [c for c in shape.iter() if local_name(c.tag) == "imagedata"]
    if images and child(shape, "textpath") is not None:
        # That of embossed WordArt only has a colour (#1325).
        images = [c for c in images if {local_name(k) for k in c.attrib} & {"id", "relid", "src"}]
    return not images


def _parse_vml_textpath_story(
    textpath: ET.Element,
    fill_color: str,
    attr: Callable[[ET.Element, str], str | None],
) -> Story | None:
    """Synthesize a text Story for VML WordArt / watermark ``<v:textpath>``."""
    text = attr(textpath, "string") or ""
    if not text:
        return None
    css = _parse_vml_css(attr(textpath, "style"))
    font_family = css.get("font-family", "Times New Roman").strip("'\"") or "Times New Roman"
    sz = _vml_length_pt(css.get("font-size"), 36.0)
    bold = css.get("font-weight", "").lower() in ("bold", "700", "800", "900")
    italic = css.get("font-style", "").lower() == "italic"
    r_pr = RunProperties(
        font=font_family,
        font_ea=font_family,
        sz=sz,
        b=bold,
        i=italic,
        color=fill_color.lstrip("#") if fill_color else "808080",
    )
    return Story(kind="textbox", blocks=[Paragraph(runs=[TextItem(text=text, r_pr=r_pr)])])


def _vml_text_dir(textbox: ET.Element | None, attr: Callable[[ET.Element, str], str | None]) -> str:
    if textbox is None:
        return "horz"
    css = _parse_vml_css(attr(textbox, "style"))
    flow = css.get("layout-flow", "").lower()
    alt = css.get("mso-layout-flow-alt", "").lower()
    if alt == "bottom-to-top":
        return "vert270"
    if "vertical-ideographic" in flow:
        return "eaVert"
    if "vertical" in flow:
        return "vert"
    return "horz"


def _vml_picture_fill(
    shape: ET.Element,
    attr: Callable[[ET.Element, str], str | None],
    media_resolver: MediaResolver | None,
) -> DmlFill | None:
    """The picture of ``v:fill type="tile"`` or ``"frame"`` (#1270); None without one."""
    fill = child(shape, "fill")
    kind = (attr(fill, "type") or "").lower() if fill is not None else ""
    # ``r:id`` in Word's files, ``o:relid`` in those of other programs; ``id`` names the element.
    rid = local_attr(fill, "relid") or _relation_id(fill)
    if kind not in ("tile", "frame") or not rid or media_resolver is None:
        return None
    image = media_resolver(rid)
    if not image:
        return None
    return DmlFill(kind="blip", blip_rid=rid, image_bytes=image, blip_tile=kind == "tile")


def _relation_id(el: ET.Element | None) -> str:
    """The value of ``r:id``, whichever of the two relationship namespaces it is in."""
    for key, value in el.attrib.items() if el is not None else ():
        if key.endswith("}id") and "relationships" in key.lower():
            return value
    return ""


def parse_vml_shape(
    shape: ET.Element,
    width: float,
    height: float,
    collect: CollectBlocks,
    attr: Callable[[ET.Element, str], str | None],
    shapetypes: Mapping[str, ET.Element] | None = None,
    image_of: ResolveBlip | None = None,
    media_resolver: MediaResolver | None = None,
) -> ShapeItem:
    """Parse VML ``rect``/``roundrect``/``oval``/``shape``/``line``/``polyline``/``group``.

    ``shapetypes`` are the ``v:shapetype`` elements read so far, by id. ``image_of`` tells
    the part of a picture in a group, and ``media_resolver`` gives the picture WordArt is
    filled with.
    """
    tag = local_name(shape.tag)
    css = _parse_vml_css(attr(shape, "style"))
    rot = vml_rotation_deg(css.get("rotation"))
    flip_raw = css.get("flip", "").lower()
    flip_h = "x" in flip_raw
    flip_v = "y" in flip_raw

    if tag == "group":
        ox, oy = _parse_vml_pair(attr(shape, "coordorigin"), (0.0, 0.0))
        cw, ch = _parse_vml_pair(attr(shape, "coordsize"), (1000.0, 1000.0))
        cw = max(1.0, cw)
        ch = max(1.0, ch)
        sx = width / cw
        sy = height / ch
        group = ShapeItem(
            name=attr(shape, "id") or "",
            width=width,
            height=height,
            rotation=rot,
            flip_h=flip_h,
            flip_v=flip_v,
            fill=DmlFill(kind="none"),
            line=DmlLine(visible=False),
        )
        for child_el in shape:
            ctag = local_name(child_el.tag)
            image_part = ""
            if ctag == "image" or (ctag in _VML_GEOMETRY and not is_vml_shape(child_el)):
                image_part = image_of(child_el) if image_of is not None else ""
                if not image_part:
                    continue
            elif ctag not in _VML_GEOMETRY:
                continue
            ccss = _parse_vml_css(attr(child_el, "style"))
            cx = _safe_float(ccss.get("left", "0").rstrip("ptpx"), 0.0)
            cy = _safe_float(ccss.get("top", "0").rstrip("ptpx"), 0.0)
            c_w = _safe_float(ccss.get("width", str(cw)).rstrip("ptpx"), cw) * sx
            c_h = _safe_float(ccss.get("height", str(ch)).rstrip("ptpx"), ch) * sy
            c_w, c_h = max(1.0, c_w), max(1.0, c_h)
            if image_part:
                sub = ShapeItem(
                    name=attr(child_el, "id") or "",
                    width=c_w,
                    height=c_h,
                    rotation=vml_rotation_deg(ccss.get("rotation")),
                    fill=DmlFill(kind="none"),
                    line=DmlLine(visible=False),
                    image_part=image_part,
                )
            else:
                sub = parse_vml_shape(
                    child_el, c_w, c_h, collect, attr, shapetypes, image_of, media_resolver
                )
            group.children.append(ShapeChild(item=sub, x=(cx - ox) * sx, y=(cy - oy) * sy))
        return group

    # A shape leaves out what the v:shapetype it names says (#1134).
    shapetype = vml_geometry.shape_type(shape, shapetypes, attr) if tag == "shape" else None
    own_attr, attr = attr, vml_geometry.with_type(shapetype, attr)
    spt = preset_code(shape, shapetype, own_attr) if tag == "shape" else None

    filled = (attr(shape, "filled") or ("f" if tag == "line" else "t")).lower() not in (
        "f",
        "false",
    )
    stroked = (attr(shape, "stroked") or "t").lower() not in ("f", "false")
    fill_color = vml_color(attr(shape, "fillcolor")) or "#FFFFFF"
    fill_alpha = 1.0
    gradient_el: ET.Element | None = None
    stroke_color = vml_color(attr(shape, "strokecolor")) or "#000000"
    stroke_w = _vml_length_pt(attr(shape, "strokeweight"), 0.75)
    vml_path_str = own_attr(shape, "path") or ""
    textpath_el: ET.Element | None = None
    shadow_el: ET.Element | None = None
    line_style: dict[str, Any] = {}
    for c in shape:
        name = local_name(c.tag)
        if name == "fill":
            on = (attr(c, "on") or "t").lower()
            if on in ("f", "false"):
                filled = False
            fill_color = vml_color(attr(c, "color")) or fill_color
            if attr(c, "opacity"):
                fill_alpha = _vml_opacity(attr(c, "opacity"))
            if (attr(c, "type") or "").lower() in ("gradient", "gradientradial"):
                gradient_el = c
        elif name == "stroke":
            on = (attr(c, "on") or "t").lower()
            if on in ("f", "false"):
                stroked = False
            stroke_color = vml_color(attr(c, "color")) or stroke_color
            stroke_w = _vml_length_pt(attr(c, "weight"), stroke_w)
            dash = VML_DASH_TO_DML.get((attr(c, "dashstyle") or "").strip().lower(), "solid")
            head, tail = (vml_arrowhead(c, side, attr) for side in ("start", "end"))
            line_style = {"dash": dash, "head": head, "tail": tail}
        elif name == "path":
            v_attr = attr(c, "v")
            if v_attr:
                vml_path_str = v_attr
        elif name == "textpath":
            textpath_el = c
        elif name == "shadow":
            shadow_el = c

    line_or_fill = stroke_color if stroked else fill_color
    bases = {"line": stroke_color, "fill": fill_color, "lineorfill": line_or_fill}
    vml_shadow = _vml_shadow(shadow_el, attr, bases) if shadow_el is not None else None

    geometry = _VML_GEOMETRY.get(tag, "rect")
    custom_path: dict[str, Any] | None = None
    preset_adj: dict[str, Any] = {}

    if tag == "line":
        fx, fy = _parse_vml_pair(attr(shape, "from"), (0.0, 0.0))
        tx, ty = _parse_vml_pair(attr(shape, "to"), (width, height))
        dx, dy = tx - fx, ty - fy
        width = max(1.0, abs(dx)) if (attr(shape, "from") or attr(shape, "to")) else width
        height = max(1.0, abs(dy)) if (attr(shape, "from") or attr(shape, "to")) else height
        if dx < 0:
            flip_h = not flip_h
        if dy < 0:
            flip_v = not flip_v
        geometry = "line"
        filled = False
    elif tag == "polyline":
        parsed_poly = _parse_vml_polyline_path(attr(shape, "points") or "")
        if parsed_poly is not None:
            pw, ph, custom_path = parsed_poly
            if "width" not in css:
                width = pw
            if "height" not in css:
                height = ph
        geometry = "custom"
    elif tag == "shape":
        if spt is not None:
            geometry = _VML_SPT_TO_GEOM.get(str(spt), "rect")
        cw, ch = _parse_vml_pair(attr(shape, "coordsize"), (21600.0, 21600.0))
        if textpath_el is None:
            adj = vml_geometry.adjustments(shape, shapetype, own_attr)
            results = vml_geometry.formula_values(shape, shapetype, adj, (cw, ch), own_attr)
            if vml_path_str:
                custom_path = _parse_vml_path(vml_path_str, cw, ch, results, adj)
            elif str(spt) not in _VML_SPT_TO_GEOM and results is not None:
                custom_path = vml_geometry.parse_path(
                    attr(shape, "path") or "", (cw, ch), results, adj
                )
            if custom_path is not None:
                geometry = "custom"
            elif spt in vml_geometry.CONNECTOR_PRESETS:
                geometry = vml_geometry.CONNECTOR_PRESETS[spt]
                preset_adj = {f"adj{i}": v / 0.216 for i, v in enumerate(adj, 1)}
            if (
                spt in vml_geometry.CONNECTOR_PRESETS
                or geometry == "line"
                or vml_geometry.is_never_filled(shape, shapetype, own_attr)
            ):
                filled = False

    textbox = next((c for c in shape if local_name(c.tag) == "textbox"), None)
    story = _text_story(textbox, collect) if textbox is not None else None
    insets = _vml_inset(attr(textbox, "inset")) if textbox is not None else DEFAULT_INSETS
    text_dir = _vml_text_dir(textbox, attr)
    text_wrap = "square"
    textpath_fit: dict[str, Any] | None = None

    if textpath_el is not None and story is None:
        story = _parse_vml_textpath_story(textpath_el, fill_color, attr)
        textpath_fit = parse_textpath_fit(shape, shapetypes or {}, attr)
        if textpath_fit is not None:
            textpath_fit["alpha"] = fill_alpha if filled else 0.0
            picture = _vml_picture_fill(shape, attr, media_resolver)
            if picture is not None:
                textpath_fit["picture"] = picture
            textpath_fit["stroke"] = (stroke_color, stroke_w) if stroked else None
        # Watermark / WordArt paints the text itself rather than a solid rectangle box
        filled = False
        stroked = False
        insets = (0.0, 0.0, 0.0, 0.0)
        text_wrap = "none"
        v_anchor = "ctr"
    else:
        v_anchor = "t"

    fill = DmlFill(kind="none")
    if filled and gradient_el is not None:
        ftype = (attr(gradient_el, "type") or "").lower()
        # Word leaves a white second colour out (#1321).
        fill = _vml_gradient(gradient_el, ftype, fill_color, fill_alpha, color2="#FFFFFF")
    elif filled:
        fill = DmlFill(kind="solid", color=fill_color, alpha=fill_alpha)
    fit_to_text = textbox is not None and "mso-fit-shape-to-text:t" in (
        (attr(textbox, "style") or "").replace(" ", "").lower()
    )
    item = ShapeItem(
        name=attr(shape, "id") or "",
        width=width,
        height=height,
        rotation=rot,
        geometry=geometry,
        custom_path=custom_path,
        adjustments=preset_adj,
        fill=fill,
        line=DmlLine(visible=stroked, color=stroke_color, width=stroke_w, **line_style),
        flip_h=flip_h,
        flip_v=flip_v,
        story=story,
        insets=insets,
        v_anchor=v_anchor,
        text_wrap=text_wrap,
        text_dir=text_dir,
        autofit="shape" if fit_to_text else "none",
    )
    if vml_shadow is not None:
        item.raw_data["shadow"] = vml_shadow
    if textpath_fit is not None:
        item.raw_data["vml_wordart"] = textpath_fit
    if width <= 0.0 or "width" not in css:
        rule = _vml_horizontal_rule(shape, own_attr)
        if rule is not None:
            item.width = 0.0  # layout knows how wide the text is
            item.raw_data["vml_hr"] = rule
    return item


def _vml_horizontal_rule(
    shape: ET.Element, attr: Callable[[ET.Element, str], str | None]
) -> dict[str, Any] | None:
    """How ``o:hr`` fills the width of the text (#1300); None for any other shape.

    ``o:hrpct`` is in tenths of a percent, and all of the width when it is left out.
    """
    if (attr(shape, "hr") or "").lower() not in ("t", "true", "1"):
        return None
    share = _safe_float(attr(shape, "hrpct"), 1000.0) / 1000.0
    align = (attr(shape, "hralign") or "left").lower()
    return {
        "pct": min(1.0, share) if share > 0.0 else 1.0,
        "align": align if align in ("left", "center", "right") else "left",
    }


def _vml_color_expr(
    raw: str | None, fill_base: str | None = None, bases: Mapping[str, str] | None = None
) -> str | None:
    """Resolve a VML color or modifier expression such as ``fill darken(118)``.

    ``bases`` has the colours that ``line``, ``shadow`` and the like stand for; without it,
    ``fill`` and ``line`` are both ``fill_base``.
    """
    if not raw:
        return None
    s = raw.strip()
    m = re.match(r"^([#a-zA-Z0-9]+)\s+(darken|lighten|add|subtract)\((\d+)\)", s, re.IGNORECASE)
    if m is None:
        return (bases or {}).get(s.lower()) or vml_color(s)
    target, op, amount = m.group(1).lower(), m.group(2).lower(), min(255, int(m.group(3)))
    if bases is not None and target in bases:
        base: str | None = bases[target]
    else:
        base = fill_base if target in ("fill", "line") else vml_color(target)
    if not base:
        return None
    hx = base.lstrip("#")
    if len(hx) != 6:
        return base
    share = amount / 255.0
    change: dict[str, Callable[[int], float]] = {
        "darken": lambda c: c * share,
        "lighten": lambda c: 255 - (255 - c) * share,
        "add": lambda c: c + amount,
        "subtract": lambda c: c - amount,
    }
    parts = (round(change[op](int(hx[i : i + 2], 16))) for i in (0, 2, 4))
    return "#" + "".join(f"{max(0, min(255, c)):02X}" for c in parts)


def _vml_stop_pos(raw: str) -> float:
    s = raw.strip().lower()
    try:
        if s.endswith("%"):
            return max(0.0, min(1.0, float(s[:-1]) / 100.0))
        if s.endswith("f"):
            return max(0.0, min(1.0, float(s[:-1]) / 65536.0))
        return max(0.0, min(1.0, float(s)))
    except ValueError:
        return 0.0


def _vml_focus(raw: str | None) -> float:
    if not raw:
        return 0.0
    s = raw.strip().lower()
    try:
        if s.endswith("%"):
            return max(-1.0, min(1.0, float(s[:-1]) / 100.0))
        if s.endswith("f"):
            return max(-1.0, min(1.0, float(s[:-1]) / 65536.0))
        val = float(s)
        return max(-1.0, min(1.0, val / 100.0 if abs(val) > 1.0 else val))
    except ValueError:
        return 0.0


def _vml_fill_attr(el: ET.Element, name: str) -> str | None:
    if name in el.attrib:
        return el.attrib[name]
    for k, v in el.attrib.items():
        if local_name(k) == name:
            return v
    return None


def _vml_gradient(vfill: ET.Element, ftype: str, c1: str, a1: float, *, color2: str) -> DmlFill:
    """The gradient of a ``v:fill`` from ``c1`` of opacity ``a1``; ``ftype`` is its ``type``.

    ``color2`` is the second colour when the file names none.
    """
    c2 = _vml_color_expr(_vml_fill_attr(vfill, "color2"), c1) or color2
    a2_raw = _vml_fill_attr(vfill, "opacity2")
    a2 = _vml_opacity(a2_raw) if a2_raw else a1
    focus = _vml_focus(_vml_fill_attr(vfill, "focus"))
    colors_raw = _vml_fill_attr(vfill, "colors")
    stops: list[tuple[float, str, float]] = []
    if colors_raw:
        for part in colors_raw.split(";"):
            tokens = part.strip().split(None, 1)
            if len(tokens) == 2:
                scol = _vml_color_expr(tokens[1], c1)
                if scol:
                    stops.append((_vml_stop_pos(tokens[0]), scol, a1))
    if not stops:
        if ftype == "gradientradial":
            if focus >= 0.999:
                stops = [(0.0, c1, a1), (1.0, c2, a2)]
            elif focus <= -0.999:
                stops = [(0.0, c2, a2), (1.0, c1, a1)]
            elif abs(focus) < 1e-6:
                stops = [(0.0, c2, a2), (1.0, c1, a1)]
            elif focus > 0:
                stops = [(0.0, c2, a2), (focus, c1, a1), (1.0, c2, a2)]
            else:
                stops = [(0.0, c1, a1), (1.0 + focus, c2, a2), (1.0, c1, a1)]
        else:
            if focus >= 0.999:
                stops = [(0.0, c2, a2), (1.0, c1, a1)]
            elif focus <= -0.999 or abs(focus) < 1e-6:
                stops = [(0.0, c1, a1), (1.0, c2, a2)]
            elif focus > 0:
                stops = [(0.0, c1, a1), (focus, c2, a2), (1.0, c1, a1)]
            else:
                stops = [(0.0, c2, a2), (1.0 + focus, c1, a1), (1.0, c2, a2)]
    if ftype == "gradientradial":
        focus_at = _vml_fill_attr(vfill, "focusposition")
        # "1" is "1,0", the right top corner: 0 is what VML leaves out (#1175).
        fx, fy = _parse_vml_pair(focus_at, (0.0, 0.0) if focus_at else (0.5, 0.5))
        fx = max(0.0, min(1.0, fx))
        fy = max(0.0, min(1.0, fy))
        return DmlFill(
            kind="gradient",
            color=c1,
            alpha=a1,
            stops=stops,
            grad_type="circle",
            fill_to_rect=(fx, fy, 1.0 - fx, 1.0 - fy),
        )
    vml_angle = _safe_float(_vml_fill_attr(vfill, "angle"), 0.0)
    dml_angle = (270.0 - vml_angle) % 360.0
    return DmlFill(
        kind="gradient",
        color=c1,
        alpha=a1,
        stops=stops,
        angle=dml_angle,
        grad_type="lin",
    )


def parse_document_background(
    bg_elem: ET.Element | None,
    solid_color: str | None = None,
    media_resolver: MediaResolver | None = None,
) -> DmlFill | None:
    """Parse ``w:background`` (solid or nested ``v:background`` / ``v:fill``) into ``DmlFill``."""
    if bg_elem is None:
        return None
    vbg = next((c for c in bg_elem if local_name(c.tag) == "background"), None)
    if vbg is not None:
        filled = (_vml_fill_attr(vbg, "filled") or "t").lower() not in ("f", "false")
        base_col = _vml_color_expr(_vml_fill_attr(vbg, "fillcolor")) or solid_color or "#FFFFFF"
        vfill = next((c for c in vbg if local_name(c.tag) == "fill"), None)
        if vfill is not None:
            if (_vml_fill_attr(vfill, "on") or "t").lower() in ("f", "false"):
                filled = False
            if not filled:
                return None
            c1 = _vml_color_expr(_vml_fill_attr(vfill, "color"), base_col) or base_col
            a1 = _vml_opacity(_vml_fill_attr(vfill, "opacity"))
            ftype = (_vml_fill_attr(vfill, "type") or "solid").lower()
            pattern_bg: dict[str, Any] = {}
            if ftype == "pattern":
                # The picture only says where which of the two colours goes (#1295).
                c2 = _vml_color_expr(_vml_fill_attr(vfill, "color2"), c1) or "#FFFFFF"
                if c1.upper() == c2.upper():
                    return DmlFill(kind="solid", color=c1, alpha=a1)
                pattern_bg = {"blip_mask": True, "bg_color": c2, "bg_alpha": a1}
            if ftype in ("tile", "frame", "pattern"):
                rid = _vml_fill_attr(vfill, "id") or _vml_fill_attr(vfill, "relid") or ""
                if rid and media_resolver is not None:
                    img = media_resolver(rid)
                    if img:
                        return DmlFill(
                            kind="blip",
                            color=c1,
                            alpha=a1,
                            blip_rid=rid,
                            image_bytes=img,
                            blip_tile=ftype in ("tile", "pattern"),
                            **pattern_bg,
                        )
            if ftype in ("gradient", "gradientradial"):
                return _vml_gradient(vfill, ftype, c1, a1, color2=c1)
            return DmlFill(kind="solid", color=c1, alpha=a1)
        if filled and base_col:
            return DmlFill(kind="solid", color=base_col, alpha=1.0)
        return None
    if solid_color:
        return DmlFill(kind="solid", color=solid_color, alpha=1.0)
    return None
