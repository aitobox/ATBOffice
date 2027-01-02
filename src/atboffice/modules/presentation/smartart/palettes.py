# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Color palettes, texture styles, and shape painting for SmartArt."""

from __future__ import annotations

from typing import Any

# 13 Built-in Palettes: [Name, Colors, Method ('span' | 'cycle'), TextColor, BaseColor]
PALETTES: dict[str, list[Any]] = {
    "ocean": ["Ocean", ["#0891B2", "#4F46E5"], "span", "#FFFFFF", "#0891B2"],
    "aurora": ["Aurora", ["#059669", "#2563EB"], "span", "#FFFFFF", "#059669"],
    "lagoon": ["Lagoon", ["#0F766E", "#0284C7"], "span", "#FFFFFF", "#0F766E"],
    "midnight": ["Midnight", ["#1E3A8A", "#7C3AED"], "span", "#FFFFFF", "#1E3A8A"],
    "berry": ["Berry", ["#7C3AED", "#DB2777"], "span", "#FFFFFF", "#7C3AED"],
    "sunset": ["Sunset", ["#EA580C", "#DB2777"], "span", "#FFFFFF", "#EA580C"],
    "fire": ["Fire", ["#B91C1C", "#EA580C"], "span", "#FFFFFF", "#B91C1C"],
    "amber": ["Amber", ["#B45309", "#CA8A04"], "span", "#FFFFFF", "#B45309"],
    "forest": ["Forest", ["#166534", "#65A30D"], "span", "#FFFFFF", "#166534"],
    "slate": ["Slate", ["#1E293B", "#64748B"], "span", "#FFFFFF", "#1E293B"],
    "vivid": [
        "Vivid",
        ["#E03131", "#E8590C", "#2F9E44", "#1971C2", "#7048E8"],
        "cycle",
        "#FFFFFF",
        "#E03131",
    ],
    "jewel": [
        "Jewel",
        ["#0E7490", "#7E22CE", "#BE123C", "#15803D", "#1D4ED8"],
        "cycle",
        "#FFFFFF",
        "#0E7490",
    ],
    "pastel": [
        "Pastel",
        ["#FBCFE8", "#BFDBFE", "#BBF7D0", "#FDE68A", "#DDD6FE"],
        "cycle",
        "#1F2937",
        "#64748B",
    ],
}

# 13 Built-in Quick Styles:
# [ID, Name, [LineRef, FillRef, EffectRef], Language ('fill' | 'outline' | 'tint')]
STYLES: list[list[Any]] = [
    ["simple", "Simple Fill", [2, 1, 0], "fill"],
    ["flat", "Flat", [0, 1, 0], "fill"],
    ["white", "White Outline", [3, 1, 0], "fill"],
    ["subtle", "Subtle Effect", [2, 1, 1], "fill"],
    ["soft", "Soft Gradient", [0, 2, 0], "fill"],
    ["moderate", "Moderate Effect", [0, 2, 2], "fill"],
    ["intense", "Intense Effect", [0, 3, 3], "fill"],
    ["lifted", "Lifted", [2, 2, 3], "fill"],
    ["gloss", "Gloss", [1, 3, 2], "fill"],
    ["outline", "Outline", [2, 1, 0], "outline"],
    ["card", "Outline Card", [1, 1, 2], "outline"],
    ["tint", "Tinted", [0, 1, 0], "tint"],
    ["tintLine", "Tinted Outline", [2, 1, 0], "tint"],
]

DEFAULT_COLORS: str = "ocean"
DEFAULT_STYLE: str = "moderate"


def mix_hex(c1: str, c2: str, t: float) -> str:
    """Linearly interpolate between two hex color codes."""
    t_clamped = max(0.0, min(1.0, float(t)))
    c1_clean = c1.lstrip("#")
    c2_clean = c2.lstrip("#")
    r1, g1, b1 = int(c1_clean[0:2], 16), int(c1_clean[2:4], 16), int(c1_clean[4:6], 16)
    r2, g2, b2 = int(c2_clean[0:2], 16), int(c2_clean[2:4], 16), int(c2_clean[4:6], 16)
    r = round(r1 + (r2 - r1) * t_clamped)
    g = round(g1 + (g2 - g1) * t_clamped)
    b = round(b1 + (b2 - b1) * t_clamped)
    return f"#{r:02X}{g:02X}{b:02X}"


def shade_hex(color: str, share: float) -> str:
    """``a:shade``: ``share`` of the light of ``color``, and black for the rest."""
    return _mix_light(color, share, 0.0)


def tint_hex(color: str, share: float) -> str:
    """``a:tint``: ``share`` of the light of ``color``, and white for the rest."""
    return _mix_light(color, share, 1.0)


def _mix_light(color: str, share: float, rest: float) -> str:
    """``share`` of the light of ``color`` and ``rest`` (0 black, 1 white) for what is left."""

    def mixed(channel: int) -> int:
        value = channel / 255.0
        light = value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4
        light = light * share + rest * (1.0 - share)
        value = light * 12.92 if light <= 0.0031308 else 1.055 * light ** (1 / 2.4) - 0.055
        return round(value * 255.0)

    digits = color.lstrip("#")
    r, g, b = (mixed(int(digits[i : i + 2], 16)) for i in (0, 2, 4))
    return f"#{r:02X}{g:02X}{b:02X}"


#: The share of the colour and the opacity of the parts of a list with pictures (#1280).
_PICTURE_PARTS = {
    "alignAccFollowNode1": (0.4, 0.9),
    "fgAccFollowNode1": (0.4, 0.9),
    "fgImgPlace1": (0.5, 1.0),
}
#: The share of the light of the colour that a bar above or below the nodes has.
_DARK_BAR = 0.8


def style_info(style_id: str) -> list[Any]:
    """Retrieve style definition entry by style id."""
    for s in STYLES:
        if s[0] == style_id:
            return s
    return STYLES[0]


def style_lang(style_id: str) -> str:
    """Retrieve style language ('fill', 'outline', or 'tint')."""
    info = style_info(style_id)
    return str(info[3]) if len(info) > 3 else "fill"


def style_refs(style_id: str) -> list[int]:
    """Retrieve style refs [line, fill, effect]."""
    return list(style_info(style_id)[2])


THEME_ACCENTS: tuple[str, ...] = ("accent1", "accent2", "accent3", "accent4", "accent5", "accent6")


def _contrast_text(hex_color: str, pal: dict[str, str]) -> str:
    """Theme text colour readable on ``hex_color`` (dk1 on light, lt1 on dark)."""
    h = hex_color.lstrip("#")
    try:
        r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    except ValueError:
        return pal.get("dk1", "#000000")
    lum = (0.299 * r + 0.587 * g + 0.114 * b) / 255.0
    return pal.get("dk1", "#000000") if lum > 0.6 else pal.get("lt1", "#FFFFFF")


def _theme_color_spec(colors_id: str, pal: dict[str, str]) -> dict[str, Any] | None:
    """Theme-based colours of imported diagrams (lectern/js/diagram.js DG.colorSpec).

    ``accentN`` colours every item in one accent, ``colorful`` gives each item its own
    accent, ``dark2`` uses the dark text colour, ``accentN-accentM`` spans two accents.
    """
    ref, _, kind = (colors_id or "accent1").partition("-")
    if ref == "colorful":
        cols = [pal[a] for a in THEME_ACCENTS if a in pal]
        if not cols:
            return None
        return {
            "name": "Colorful",
            "cols": cols,
            "meth": "cycle",
            "base": pal.get("accent1", cols[0]),
            "texts": [_contrast_text(c, pal) for c in cols],
        }
    if ref not in THEME_ACCENTS and ref != "dark2":
        return None
    base = pal.get("dk2" if ref == "dark2" else ref)
    if not base:
        return None
    if kind in THEME_ACCENTS and pal.get(kind):
        return {
            "name": colors_id,
            "cols": [base, pal[kind]],
            "meth": "span",
            "base": base,
            "texts": [_contrast_text(base, pal)],
        }
    return {
        "name": colors_id,
        "cols": [base],
        "meth": "repeat",
        "base": base,
        "texts": [_contrast_text(base, pal)],
    }


def color_spec(colors_id: str, pal: Any = None) -> dict[str, Any]:
    """Resolve color specification: colors, method, base color, and text colors."""
    if colors_id not in PALETTES and isinstance(pal, dict):
        themed = _theme_color_spec(colors_id, pal)
        if themed is not None:
            return themed
    p = PALETTES.get(colors_id) or PALETTES[DEFAULT_COLORS]
    name, cols, meth = p[0], list(p[1]), p[2]
    text_color = p[3] if len(p) > 3 else "#FFFFFF"
    base_color = p[4] if len(p) > 4 else cols[0]
    return {
        "name": name,
        "cols": cols,
        "meth": meth,
        "base": base_color,
        "texts": [text_color],
    }


def paint_shape(s: dict[str, Any], sa: dict[str, Any], pal: Any = None) -> dict[str, Any]:
    """Calculate fill, line, shadow, and text formatting for a laid-out SmartArt shape."""
    colors_id = sa.get("colors") or DEFAULT_COLORS
    style_id = sa.get("style") or DEFAULT_STYLE
    if pal is None:
        pal = sa.get("theme")
    spec = color_spec(colors_id, pal)

    cols = spec["cols"]
    n_cols = len(cols)
    meth = spec["meth"]
    base = spec["base"]
    texts = spec["texts"]

    idx = s.get("colorIdx", 0)
    cnt = s.get("colorCnt", 1)
    alpha = s.get("alpha", 1.0)
    role = s.get("role", "node")
    lang = style_lang(style_id)
    venn = s.get("styleLbl") == "vennNode1"

    # Step in span or item in cycle
    if meth == "cycle" and role != "conn":
        c = cols[idx % n_cols]
    elif meth == "span":
        if cnt > 1:
            t = (idx / (cnt - 1)) * (n_cols - 1)
            k = min(n_cols - 2, int(t))
            c = mix_hex(cols[k], cols[k + 1], t - k)
        else:
            c = cols[0]
    else:
        c = base

    if s.get("styleLbl") in _PICTURE_PARTS:
        share, opacity = _PICTURE_PARTS[s["styleLbl"]]
        pale = tint_hex(c, share)
        follows = role == "band" or s["styleLbl"] == "fgAccFollowNode1"
        edge = pale if follows else (pal or {}).get("lt1", "#FFFFFF")
        return {
            "fill": {"t": "solid", "c": pale, "a": opacity},
            "line": {"c": edge, "w": 1.0, "dash": "solid"},
            "shadow": None,
            "text": None,
        }

    if s.get("styleLbl") == "dkBgShp":  # the bars of a Table List (#1329)
        return {
            "fill": {"t": "solid", "c": shade_hex(c, _DARK_BAR), "a": 1.0},
            "line": {"t": "none"},
            "shadow": None,
            "text": (pal or {}).get("lt1", "#FFFFFF"),
        }

    if s.get("styleLbl") == "parChTrans1D1":  # the brace of a bracket list (#1363)
        return {
            "fill": {"t": "none"},
            "line": {"c": shade_hex(c, 0.6), "w": 2.0, "dash": "solid"},
            "shadow": None,
            "text": None,
        }

    if s.get("tintShare"):  # Office's arrows: a tint of the colour, without a line (#1307)
        return {
            "fill": {"t": "solid", "c": tint_hex(c, s["tintShare"]), "a": 1.0},
            "line": {"t": "none"},
            "shadow": None,
            "text": None,
        }

    # Sub-item bullets / cards, and tinted group containers (groupedList)
    if role in ("child", "node") and s.get("tint") and not s.get("noFill"):
        return {
            "fill": {"t": "solid", "c": c, "a": 0.18},
            "line": {"c": c, "w": 1.0, "dash": "solid"} if s.get("line") else {"t": "none"},
            "shadow": None,
            "text": "#1F2937",
        }
    if s.get("frame"):
        return {
            "fill": {
                "t": "solid",
                "c": (pal or {}).get("lt1", "#FFFFFF"),
                "a": s.get("alpha", 0.9),
            },
            "line": {"c": c, "w": s.get("edge", 2.0), "dash": "solid"},
            "shadow": None,
            "text": (pal or {}).get("dk1", "#1F2937"),
        }
    if role == "child" or s.get("noFill"):
        return {
            "fill": {"t": "none"},
            "line": {"t": "none"},
            "shadow": None,
            "text": (pal or {}).get(s.get("ink"), "#1F2937"),
        }
    if role == "conn":
        return {
            "fill": {"t": "none"},
            "line": {"c": c, "w": 1.5, "dash": "solid"},
            "shadow": None,
            "text": None,
        }
    if role == "ring":
        return {
            "fill": {"t": "none"},
            "line": {"c": c, "a": 0.4, "w": 8.0, "dash": "solid"},
            "shadow": None,
            "text": None,
        }
    if role == "bg":
        return {
            "fill": {"t": "solid", "c": c, "a": 0.25},
            "line": {"t": "none"},
            "shadow": None,
            "text": None,
        }
    if s.get("styleLbl") == "fgShp":  # lies on the nodes, so it is light and has an edge
        light = (pal or {}).get("lt1", "#FFFFFF")
        return {
            "fill": {"t": "solid", "c": mix_hex(c, light, 0.4), "a": 1.0},
            "line": {"c": light, "w": 2.0, "dash": "solid"},
            "shadow": None,
            "text": None,
        }
    if role == "arrow":
        return {
            "fill": {"t": "solid", "c": c, "a": alpha * (0.3 if s.get("big") else 0.6)},
            "line": {"t": "none"},
            "shadow": None,
            "text": None,
        }

    # Style effects & shadows
    refs = style_refs(style_id)
    fx = refs[2]
    shadow = (
        {"c": "#000000", "a": 0.25, "dx": 0.0, "dy": float(fx), "blur": float(fx) * 2.0}
        if fx > 0 and not venn
        else None
    )

    # Text color
    default_text = "#1F2937" if venn else texts[idx % len(texts)]
    if s.get("styleLbl") == "alignNode1":  # its style has the light colour (#1328)
        default_text = (pal or {}).get("lt1", default_text)

    if lang == "outline":
        return {
            "fill": {"t": "solid", "c": "#FFFFFF", "a": alpha},
            "line": {"c": c, "w": 1.5, "dash": "solid"},
            "shadow": shadow,
            "text": "#1F2937" if venn else c,
        }
    if lang == "tint":
        tint_c = mix_hex(c, "#FFFFFF", 0.75)
        return {
            "fill": {"t": "solid", "c": tint_c, "a": 0.7 if venn else alpha},
            "line": {"c": c, "w": 1.0, "dash": "solid"},
            "shadow": shadow,
            "text": "#1F2937" if venn else c,
        }

    # Standard fill
    edge_line: dict[str, Any] = {"t": "none"}
    if s.get("edge"):  # a line in the colour of the paper, as Office gives its nodes
        edge_line = {"c": (pal or {}).get("lt1", "#FFFFFF"), "w": s["edge"], "dash": "solid"}
        if venn:
            default_text = (pal or {}).get("dk1", default_text)
    return {
        "fill": {"t": "solid", "c": c, "a": alpha},
        "line": edge_line,
        "shadow": shadow,
        "text": default_text,
    }
