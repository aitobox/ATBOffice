# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Qt-free DrawingML helpers shared by the document readers.

Resolves DrawingML color elements (``a:srgbClr``, ``a:schemeClr``, ``a:hslClr``,
``a:prstClr``, ...) and fill elements (``a:solidFill``, ``a:gradFill``,
``a:pattFill``, ``a:blipFill`` ...) into plain values, and evaluates ``a:custGeom``
``avLst``/``gdLst`` guide formulas into the ``custom_path`` dictionary understood by
``geometry_helper.create_shape_path``.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field

from atboffice.modules.presentation.models.designs import apply_color_mods
from atboffice.modules.spreadsheet.models.color_utils import (
    DEFAULT_THEME_COLORS,
    THEME_COLOR_ORDER,
    hsl_to_rgb,
)
from atboffice.vfs import etree as ET

# Spreadsheet/default color map: text/background aliases -> theme slots.
SCHEME_ALIASES: dict[str, str] = {"tx1": "dk1", "bg1": "lt1", "tx2": "dk2", "bg2": "lt2"}

# All 140 ECMA-376 ST_PresetColorVal named colors (plus common grey spelling aliases).
PRESET_COLORS: dict[str, str] = {
    "aliceBlue": "#F0F8FF",
    "antiqueWhite": "#FAEBD7",
    "aqua": "#00FFFF",
    "aquamarine": "#7FFFD4",
    "azure": "#F0FFFF",
    "beige": "#F5F5DC",
    "bisque": "#FFE4C4",
    "black": "#000000",
    "blanchedAlmond": "#FFEBCD",
    "blue": "#0000FF",
    "blueViolet": "#8A2BE2",
    "brown": "#A52A2A",
    "burlyWood": "#DEB887",
    "cadetBlue": "#5F9EA0",
    "chartreuse": "#7FFF00",
    "chocolate": "#D2691E",
    "coral": "#FF7F50",
    "cornflowerBlue": "#6495ED",
    "cornsilk": "#FFF8DC",
    "crimson": "#DC143C",
    "cyan": "#00FFFF",
    "dkBlue": "#00008B",
    "dkCyan": "#008B8B",
    "dkGoldenrod": "#B8860B",
    "dkGray": "#A9A9A9",
    "dkGrey": "#A9A9A9",
    "dkGreen": "#006400",
    "dkKhaki": "#BDB76B",
    "dkMagenta": "#8B008B",
    "dkOliveGreen": "#556B2F",
    "dkOrange": "#FF8C00",
    "dkOrchid": "#9932CC",
    "dkRed": "#8B0000",
    "dkSalmon": "#E9967A",
    "dkSeaGreen": "#8FBC8F",
    "dkSlateBlue": "#483D8B",
    "dkSlateGray": "#2F4F4F",
    "dkSlateGrey": "#2F4F4F",
    "dkTurquoise": "#00CED1",
    "dkViolet": "#9400D3",
    "deepPink": "#FF1493",
    "deepSkyBlue": "#00BFFF",
    "dimGray": "#696969",
    "dimGrey": "#696969",
    "dodgerBlue": "#1E90FF",
    "firebrick": "#B22222",
    "floralWhite": "#FFFAF0",
    "forestGreen": "#228B22",
    "fuchsia": "#FF00FF",
    "gainsboro": "#DCDCDC",
    "ghostWhite": "#F8F8FF",
    "gold": "#FFD700",
    "goldenrod": "#DAA520",
    "gray": "#808080",
    "grey": "#808080",
    "green": "#008000",
    "greenYellow": "#ADFF2F",
    "honeydew": "#F0FFF0",
    "hotPink": "#FF69B4",
    "indianRed": "#CD5C5C",
    "indigo": "#4B0082",
    "ivory": "#FFFFF0",
    "khaki": "#F0E68C",
    "lavender": "#E6E6FA",
    "lavenderBlush": "#FFF0F5",
    "lawnGreen": "#7CFC00",
    "lemonChiffon": "#FFFACD",
    "ltBlue": "#ADD8E6",
    "ltCoral": "#F08080",
    "ltCyan": "#E0FFFF",
    "ltGoldenrodYellow": "#FAFAD2",
    "ltGray": "#D3D3D3",
    "ltGrey": "#D3D3D3",
    "ltGreen": "#90EE90",
    "ltPink": "#FFB6C1",
    "ltSalmon": "#FFA07A",
    "ltSeaGreen": "#20B2AA",
    "ltSkyBlue": "#87CEFA",
    "ltSlateGray": "#778899",
    "ltSlateGrey": "#778899",
    "ltSteelBlue": "#B0C4DE",
    "ltYellow": "#FFFFE0",
    "lime": "#00FF00",
    "limeGreen": "#32CD32",
    "linen": "#FAF0E6",
    "magenta": "#FF00FF",
    "maroon": "#800000",
    "medAquamarine": "#66CDAA",
    "medBlue": "#0000CD",
    "medOrchid": "#BA55D3",
    "medPurple": "#9370DB",
    "medSeaGreen": "#3CB371",
    "medSlateBlue": "#7B68EE",
    "medSpringGreen": "#00FA9A",
    "medTurquoise": "#48D1CC",
    "medVioletRed": "#C71585",
    "midnightBlue": "#191970",
    "mintCream": "#F5FFFA",
    "mistyRose": "#FFE4E1",
    "moccasin": "#FFE4B5",
    "navajoWhite": "#FFDEAD",
    "navy": "#000080",
    "oldLace": "#FDF5E6",
    "olive": "#808000",
    "oliveDrab": "#6B8E23",
    "orange": "#FFA500",
    "orangeRed": "#FF4500",
    "orchid": "#DA70D6",
    "paleGoldenrod": "#EEE8AA",
    "paleGreen": "#98FB98",
    "paleTurquoise": "#AFEEEE",
    "paleVioletRed": "#DB7093",
    "papayaWhip": "#FFEFD5",
    "peachPuff": "#FFDAB9",
    "peru": "#CD853F",
    "pink": "#FFC0CB",
    "plum": "#DDA0DD",
    "powderBlue": "#B0E0E6",
    "purple": "#800080",
    "red": "#FF0000",
    "rosyBrown": "#BC8F8F",
    "royalBlue": "#4169E1",
    "saddleBrown": "#8B4513",
    "salmon": "#FA8072",
    "sandyBrown": "#F4A460",
    "seaGreen": "#2E8B57",
    "seaShell": "#FFF5EE",
    "sienna": "#A0522D",
    "silver": "#C0C0C0",
    "skyBlue": "#87CEEB",
    "slateBlue": "#6A5ACD",
    "slateGray": "#708090",
    "slateGrey": "#708090",
    "snow": "#FFFAFA",
    "springGreen": "#00FF7F",
    "steelBlue": "#4682B4",
    "tan": "#D2B48C",
    "teal": "#008080",
    "thistle": "#D8BFD8",
    "tomato": "#FF6347",
    "turquoise": "#40E0D0",
    "violet": "#EE82EE",
    "wheat": "#F5DEB3",
    "white": "#FFFFFF",
    "whiteSmoke": "#F5F5F5",
    "yellow": "#FFFF00",
    "yellowGreen": "#9ACD32",
}

COLOR_TAGS = ("srgbClr", "schemeClr", "sysClr", "prstClr", "scrgbClr", "hslClr")
FILL_TAGS = ("noFill", "solidFill", "gradFill", "pattFill", "grpFill", "blipFill")

MediaResolver = Callable[[str], bytes | None]


@dataclass
class DmlFill:
    """A resolved DrawingML fill."""

    kind: str = "solid"  # "none", "solid", "gradient", "pattern", "blip"
    color: str = "#000000"
    alpha: float = 1.0
    stops: list[tuple[float, str, float]] = field(default_factory=list)  # (pos 0..1, color, alpha)
    angle: float = 90.0  # gradient direction in degrees, clockwise from +x (y down)
    grad_type: str = "lin"  # "lin", "circle", "rect", "shape"
    fill_to_rect: tuple[float, float, float, float] | None = None  # (l, t, r, b), 0..1 is inside
    pattern: str = ""
    bg_color: str = "#FFFFFF"
    bg_alpha: float = 1.0
    blip_rid: str = ""
    image_bytes: bytes | None = field(default=None, repr=False, compare=False)
    blip_tile: bool = False
    # The picture is a black and white mask: black shows ``bg_color``, white ``color`` (#1320).
    blip_mask: bool = False
    src_rect: tuple[float, float, float, float] | None = None  # (l, t, r, b) in 0..1
    # Where a stretched picture goes, when not over the whole shape: what (l, t, r, b) leave
    # free, in parts of its size. Negative ones reach out of the shape (#1379).
    fill_rect: tuple[float, float, float, float] | None = None


def local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def local_attr(el: ET.Element | None, name: str, default: str | None = None) -> str | None:
    """Retrieve attribute matching ``name`` ignoring namespace URI prefixes."""
    if el is None:
        return default
    if name in el.attrib:
        return el.attrib[name]
    for k, v in el.attrib.items():
        if local_name(k) == name:
            return v
    return default


def child(el: ET.Element | None, name: str) -> ET.Element | None:
    if el is None:
        return None
    for c in el:
        if local_name(c.tag) == name:
            return c
    return None


def children(el: ET.Element | None, name: str) -> list[ET.Element]:
    if el is None:
        return []
    return [c for c in el if local_name(c.tag) == name]


def theme_map(theme_colors: Sequence[str] | None) -> dict[str, str]:
    """Map theme slot names (``accent1`` ...) to ``#RRGGBB`` from an ordered color list."""
    if not theme_colors:
        theme_colors = DEFAULT_THEME_COLORS
    return {name: col for name, col in zip(THEME_COLOR_ORDER, theme_colors)}


def _pct(el: ET.Element, attr: str = "val", default: float = 0.0) -> float:
    """A DrawingML percentage as a fraction: thousandths of a percent ("15000"), or
    the "15%" form that Strict Open XML files use."""
    raw = el.get(attr)
    if raw is None:
        return default
    try:
        if raw.endswith("%"):
            return float(raw[:-1]) / 100.0
        return float(raw) / 100000.0
    except ValueError:
        return default


def _parse_rect_box(el: ET.Element | None) -> tuple[float, float, float, float] | None:
    if el is None:
        return None
    return (
        max(0.0, min(1.0, _pct(el, "l", 0.0))),
        max(0.0, min(1.0, _pct(el, "t", 0.0))),
        max(0.0, min(1.0, _pct(el, "r", 0.0))),
        max(0.0, min(1.0, _pct(el, "b", 0.0))),
    )


def _parse_focus_rect(el: ET.Element | None) -> tuple[float, float, float, float] | None:
    """An ``a:fillToRect`` or ``a:fillRect``, whose sides may lie outside the shape (#1277)."""
    if el is None:
        return None
    return _pct(el, "l", 0.0), _pct(el, "t", 0.0), _pct(el, "r", 0.0), _pct(el, "b", 0.0)


def resolve_color(
    el: ET.Element | None,
    theme: Mapping[str, str],
    ph_color: tuple[str, float] | None = None,
) -> tuple[str, float] | None:
    """Resolve a DrawingML color element to ``(#RRGGBB, alpha)``; ``None`` if unknown."""
    if el is None:
        return None
    tag = local_name(el.tag)
    base: str | None = None
    alpha = 1.0
    if tag == "srgbClr":
        val = (el.get("val") or "").strip()
        if len(val) == 6:
            base = f"#{val.upper()}"
    elif tag == "schemeClr":
        val = el.get("val") or ""
        if val == "phClr":
            if ph_color is None:
                return None
            base, alpha = ph_color
        else:
            base = theme.get(SCHEME_ALIASES.get(val, val))
    elif tag == "sysClr":
        last = (el.get("lastClr") or "").strip()
        if len(last) == 6:
            base = f"#{last.upper()}"
        else:
            base = "#FFFFFF" if (el.get("val") or "").lower() == "window" else "#000000"
    elif tag == "prstClr":
        base = PRESET_COLORS.get(el.get("val") or "")
    elif tag == "scrgbClr":
        try:
            rgb = [float(el.get(k, "0")) / 100000.0 for k in ("r", "g", "b")]
        except ValueError:
            return None
        comps = [
            round(255 * (12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055))
            for c in (max(0.0, min(1.0, v)) for v in rgb)
        ]
        base = "#{:02X}{:02X}{:02X}".format(*comps)
    elif tag == "hslClr":
        try:
            hue_deg = float(el.get("hue", "0")) / 60000.0
            sat = max(0.0, min(1.0, float(el.get("sat", "0")) / 100000.0))
            lum = max(0.0, min(1.0, float(el.get("lum", "0")) / 100000.0))
        except ValueError:
            return None
        r, g, b = hsl_to_rgb((hue_deg % 360.0) / 360.0, sat, lum)
        base = f"#{r:02X}{g:02X}{b:02X}"
    if base is None:
        return None

    mods: list[dict[str, float | str]] = []
    for m in el:
        name = local_name(m.tag)
        if name == "alpha":
            alpha = _pct(m, default=1.0)
        elif name == "alphaMod":
            alpha *= _pct(m, default=1.0)
        elif name == "alphaOff":
            alpha += _pct(m)
        else:
            raw = m.get("val", "0") or "0"
            try:
                # Strict files write percentages as "15%"; the modifiers take thousandths.
                val = float(raw[:-1]) * 1000.0 if raw.endswith("%") else float(raw)
            except ValueError:
                continue
            mods.append({"name": name, "val": val})
    return apply_color_mods(base, mods), max(0.0, min(1.0, alpha))


def first_color(
    el: ET.Element | None,
    theme: Mapping[str, str],
    ph_color: tuple[str, float] | None = None,
) -> tuple[str, float] | None:
    """Resolve the first color child of ``el`` (e.g. a ``solidFill`` or ``fillRef``)."""
    if el is None:
        return None
    for c in el:
        if local_name(c.tag) in COLOR_TAGS:
            return resolve_color(c, theme, ph_color)
    return None


def parse_fill_element(
    el: ET.Element,
    theme: Mapping[str, str],
    group_fill: DmlFill | None = None,
    ph_color: tuple[str, float] | None = None,
    media_resolver: MediaResolver | None = None,
) -> DmlFill | None:
    """Resolve one fill element (``solidFill``, ``gradFill``, ``pattFill``, ``blipFill`` ...)."""
    tag = local_name(el.tag)
    if tag == "noFill":
        return DmlFill(kind="none")
    if tag == "grpFill":
        return group_fill
    if tag == "solidFill":
        res = first_color(el, theme, ph_color)
        if res is None:
            return None
        return DmlFill(kind="solid", color=res[0], alpha=res[1])
    if tag == "gradFill":
        stops: list[tuple[float, str, float]] = []
        gs_lst = child(el, "gsLst")
        for gs in gs_lst if gs_lst is not None else []:
            if local_name(gs.tag) != "gs":
                continue
            res = first_color(gs, theme, ph_color)
            if res is None:
                continue
            try:
                pos = max(0.0, min(1.0, float(gs.get("pos", "0")) / 100000.0))
            except ValueError:
                pos = 0.0
            stops.append((pos, res[0], res[1]))
        if not stops:
            return None
        stops.sort(key=lambda s: s[0])
        grad_type = "lin"
        fill_to_rect: tuple[float, float, float, float] | None = None
        angle = 0.0
        path_el = child(el, "path")
        if path_el is not None:
            grad_type = path_el.get("path", "circle") or "circle"
            fill_to_rect = _parse_focus_rect(child(path_el, "fillToRect"))
            angle = 90.0
        lin = child(el, "lin")
        if lin is not None:
            grad_type = "lin"
            try:
                angle = float(lin.get("ang", "0")) / 60000.0
            except ValueError:
                angle = 0.0
        return DmlFill(
            kind="gradient",
            color=stops[0][1],
            alpha=stops[0][2],
            stops=stops,
            angle=angle,
            grad_type=grad_type,
            fill_to_rect=fill_to_rect,
        )
    if tag == "pattFill":
        fg = first_color(child(el, "fgClr"), theme, ph_color) or ("#000000", 1.0)
        bg = first_color(child(el, "bgClr"), theme, ph_color) or ("#FFFFFF", 1.0)
        return DmlFill(
            kind="pattern",
            color=fg[0],
            alpha=fg[1],
            pattern=el.get("prst", "pct50") or "pct50",
            bg_color=bg[0],
            bg_alpha=bg[1],
        )
    if tag == "blipFill":
        blip = child(el, "blip")
        rid = (local_attr(blip, "embed") or "") if blip is not None else ""
        img_bytes = media_resolver(rid) if (rid and media_resolver is not None) else None
        is_tile = child(el, "tile") is not None
        src_rect = _parse_rect_box(child(el, "srcRect"))
        fill_rect = _parse_focus_rect(child(child(el, "stretch"), "fillRect"))
        return DmlFill(
            kind="blip",
            blip_rid=rid,
            image_bytes=img_bytes,
            blip_tile=is_tile,
            src_rect=src_rect,
            fill_rect=fill_rect if any(fill_rect or ()) else None,
        )
    return None


def parse_fill(
    sp_pr: ET.Element | None,
    theme: Mapping[str, str],
    group_fill: DmlFill | None = None,
    media_resolver: MediaResolver | None = None,
) -> DmlFill | None:
    """Return the explicit fill of a ``spPr``/``grpSpPr`` element, or ``None`` if absent."""
    if sp_pr is None:
        return None
    for c in sp_pr:
        if local_name(c.tag) in FILL_TAGS:
            return parse_fill_element(c, theme, group_fill, media_resolver=media_resolver)
    return None


def guide_env(w: float, h: float) -> dict[str, float]:
    """Initialize built-in DrawingML geometry guide variables for a box ``(w, h)``."""
    ssv = min(w, h)
    ls = max(w, h)
    env: dict[str, float] = {
        "w": w,
        "h": h,
        "l": 0.0,
        "t": 0.0,
        "r": w,
        "b": h,
        "hc": w / 2.0,
        "vc": h / 2.0,
        "ls": ls,
        "ss": ssv,
        "cd2": 10800000.0,
        "cd4": 5400000.0,
        "cd8": 2700000.0,
        "3cd4": 16200000.0,
        "3cd8": 8100000.0,
        "5cd8": 13500000.0,
        "7cd8": 18900000.0,
    }
    for d in (2, 3, 4, 5, 6, 8, 10, 12, 16, 32):
        env[f"wd{d}"] = w / d
        env[f"hd{d}"] = h / d
        env[f"ssd{d}"] = ssv / d
    return env


def eval_guides(guide_list: Sequence[ET.Element], env: dict[str, float]) -> dict[str, float]:
    """Evaluate DrawingML ``<a:gd>`` guide formulas in order, mutating and returning ``env``."""

    def val(tok: str | None) -> float:
        if tok is None:
            return 0.0
        if tok in env:
            return env[tok]
        try:
            return float(tok)
        except (TypeError, ValueError):
            return 0.0

    def rad(a: float) -> float:
        return (a / 60000.0) * math.pi / 180.0

    for gd in guide_list:
        name = local_attr(gd, "name")
        fmla = (local_attr(gd, "fmla") or "").strip().split()
        if not name or not fmla:
            continue
        op = fmla[0]
        x = val(fmla[1] if len(fmla) > 1 else None)
        y = val(fmla[2] if len(fmla) > 2 else None)
        z = val(fmla[3] if len(fmla) > 3 else None)
        res = 0.0
        if op == "val":
            res = x
        elif op == "*/":
            res = (x * y) / z if z != 0.0 else 0.0
        elif op == "+-":
            res = x + y - z
        elif op == "+/":
            res = (x + y) / z if z != 0.0 else 0.0
        elif op == "?:":
            res = y if x > 0.0 else z
        elif op == "abs":
            res = abs(x)
        elif op == "at2":
            res = (math.atan2(y, x) * 180.0 / math.pi) * 60000.0
        elif op == "cat2":
            res = x * math.cos(math.atan2(z, y))
        elif op == "sat2":
            res = x * math.sin(math.atan2(z, y))
        elif op == "cos":
            res = x * math.cos(rad(y))
        elif op == "sin":
            res = x * math.sin(rad(y))
        elif op == "tan":
            res = x * math.tan(rad(y))
        elif op == "max":
            res = max(x, y)
        elif op == "min":
            res = min(x, y)
        elif op == "mod":
            res = math.sqrt(x * x + y * y + z * z)
        elif op == "pin":
            res = x if y < x else (z if y > z else y)
        elif op == "sqrt":
            res = math.sqrt(max(0.0, x))
        env[name] = res if math.isfinite(res) else 0.0
    return env


def _safe_float(raw: str | None, default: float = 0.0) -> float:
    if raw is None:
        return default
    try:
        return float(raw)
    except (TypeError, ValueError):
        return default


def parse_cust_geom(
    cust: ET.Element | None,
    w_emu: float = 0.0,
    h_emu: float = 0.0,
) -> dict[str, list[dict]] | None:
    """Convert ``a:custGeom`` (with ``avLst``/``gdLst`` guide formulas) to ``custom_path``."""
    if cust is None:
        return None
    path_lst = child(cust, "pathLst")
    if path_lst is None:
        return None

    av_lst = child(cust, "avLst")
    gd_lst = child(cust, "gdLst")
    has_guides = (av_lst is not None and len(av_lst) > 0) or (
        gd_lst is not None and len(gd_lst) > 0
    )

    # Guide coordinate space: prefer explicit ext_w/ext_h, else first path's w/h, else 100000.
    base_w = float(w_emu or 0.0)
    base_h = float(h_emu or 0.0)
    if base_w <= 0.0 or base_h <= 0.0:
        for p in children(path_lst, "path"):
            pw_try = _safe_float(p.get("w"), 0.0)
            ph_try = _safe_float(p.get("h"), 0.0)
            if pw_try > 0.0 and base_w <= 0.0:
                base_w = pw_try
            if ph_try > 0.0 and base_h <= 0.0:
                base_h = ph_try
            if base_w > 0.0 and base_h > 0.0:
                break
    if base_w <= 0.0:
        base_w = 100000.0
    if base_h <= 0.0:
        base_h = 100000.0

    env = guide_env(base_w, base_h)
    if av_lst is not None:
        eval_guides(children(av_lst, "gd"), env)
    if gd_lst is not None:
        eval_guides(children(gd_lst, "gd"), env)

    def resolve_coord(tok: str | None) -> float:
        if tok is None:
            raise ValueError("missing coord")
        if tok in env:
            return env[tok]
        return float(tok)

    paths: list[dict] = []
    for p in path_lst:
        if local_name(p.tag) != "path":
            continue
        try:
            pw_attr = p.get("w")
            ph_attr = p.get("h")
            default_pw = base_w if has_guides or w_emu > 0 else 0.0
            default_ph = base_h if has_guides or h_emu > 0 else 0.0
            pw = float(pw_attr) if pw_attr is not None else default_pw
            ph = float(ph_attr) if ph_attr is not None else default_ph
            cmds: list[list] = []
            for cmd in p:
                op = local_name(cmd.tag)
                pts = [
                    (resolve_coord(pt.get("x")), resolve_coord(pt.get("y")))
                    for pt in cmd
                    if local_name(pt.tag) == "pt"
                ]
                if op == "moveTo" and pts:
                    cmds.append(["M", *pts[0]])
                elif op == "lnTo" and pts:
                    cmds.append(["L", *pts[0]])
                elif op == "cubicBezTo" and len(pts) >= 3:
                    cmds.append(["C", *pts[0], *pts[1], *pts[2]])
                elif op == "quadBezTo" and len(pts) >= 2:
                    cmds.append(["Q", *pts[0], *pts[1]])
                elif op == "arcTo":
                    cmds.append(
                        [
                            "A",
                            resolve_coord(cmd.get("wR", "0")),
                            resolve_coord(cmd.get("hR", "0")),
                            resolve_coord(cmd.get("stAng", "0")) / 60000.0,
                            resolve_coord(cmd.get("swAng", "0")) / 60000.0,
                        ]
                    )
                elif op == "close":
                    cmds.append(["Z"])
        except ValueError:
            continue
        if cmds:
            paths.append(
                {
                    "w": pw,
                    "h": ph,
                    "cmds": cmds,
                    "fill": p.get("fill", "norm"),
                    "stroke": p.get("stroke", "1") not in ("0", "false"),
                }
            )
    return {"paths": paths} if paths else None
