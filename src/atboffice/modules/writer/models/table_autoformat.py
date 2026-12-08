# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Word 2003 Table AutoFormat styles (表格自动套用格式).

Each gallery entry is a compact spec that :func:`build_table_style` turns into a real
table :class:`Style` with ``w:tblBorders``, table shading and conditional
``w:tblStylePr`` parts, so the canvas, the dialog preview and the saved DOCX all use
the same definition. Colours follow the Word 2003 gallery closely, not pixel-exactly.
"""

from __future__ import annotations

from typing import Any

from atboffice.modules.writer.models.properties import (
    BorderProperties,
    RunProperties,
    ShadingProperties,
)
from atboffice.modules.writer.models.styles import Style

_BLACK = "000000"
_WHITE = "FFFFFF"
_GRAY = "808080"
_SILVER = "C0C0C0"
_NAVY = "000080"
_MAROON = "800000"
_TEAL = "008080"
_OLIVE = "808000"
_PURPLE = "800080"
_YELLOW = "FFFF00"
_GREEN = "008000"

_Border = tuple[str, float, str]
_THIN: _Border = ("single", 0.5, _BLACK)
_THICK: _Border = ("single", 1.5, _BLACK)
_DOUBLE: _Border = ("double", 0.5, _BLACK)


def _all(b: _Border) -> dict[str, _Border]:
    return {s: b for s in ("top", "left", "bottom", "right", "insideH", "insideV")}


def _outer(b: _Border) -> dict[str, _Border]:
    return {s: b for s in ("top", "left", "bottom", "right")}


def _tb(b: _Border) -> dict[str, _Border]:
    return {"top": b, "bottom": b}


# name -> spec. Spec keys: ``borders`` (table-level sides), ``fill``/``color`` (whole
# table), ``firstRow``/``lastRow``/``firstCol``/``lastCol`` and ``band1Horz``/
# ``band2Horz``/``band1Vert``/``band2Vert`` part dicts with ``fill``, ``color``, ``b``,
# ``i`` and per-side ``borders``.
_SPECS: dict[str, dict[str, Any]] = {
    "Table 3D effects 1": {
        "borders": {**_outer(("single", 0.5, _GRAY)), "insideH": ("single", 0.5, _WHITE)},
        "fill": _SILVER,
        "firstRow": {"b": True, "borders": {"bottom": ("single", 0.5, _GRAY)}},
    },
    "Table 3D effects 2": {
        "borders": _outer(("single", 0.5, _GRAY)),
        "firstRow": {"fill": _SILVER, "b": True},
        "firstCol": {"fill": _SILVER},
    },
    "Table 3D effects 3": {
        "borders": {**_outer(("single", 0.5, _GRAY)), "insideV": ("single", 0.5, _WHITE)},
        "fill": _SILVER,
        "firstRow": {"fill": _GRAY, "color": _WHITE, "b": True},
    },
    "Table Classic 1": {
        "borders": _tb(_THICK),
        "firstRow": {"i": True, "borders": {"bottom": _THIN}},
        "firstCol": {"borders": {"right": _THIN}},
        "lastRow": {"borders": {"top": _THIN}},
    },
    "Table Classic 2": {
        "borders": _outer(_THICK),
        "firstRow": {"fill": _PURPLE, "color": _WHITE, "b": True},
        "firstCol": {"b": True, "borders": {"right": _THIN}},
    },
    "Table Classic 3": {
        "borders": _outer(_THICK),
        "fill": _NAVY,
        "color": _WHITE,
        "firstRow": {"i": True, "b": True, "borders": {"bottom": ("single", 0.5, _WHITE)}},
    },
    "Table Classic 4": {
        "borders": {**_outer(_THIN), "insideH": _THIN},
        "firstRow": {"fill": _NAVY, "color": _WHITE, "b": True},
        "lastRow": {"b": True, "borders": {"top": _DOUBLE}},
    },
    "Table Colorful 1": {
        "borders": _outer(_THICK),
        "fill": _TEAL,
        "color": _WHITE,
        "firstRow": {"fill": _BLACK, "b": True, "i": True},
        "firstCol": {"b": True},
    },
    "Table Colorful 2": {
        "borders": _outer(_THICK),
        "firstRow": {"fill": _YELLOW, "b": True, "i": True},
        "band1Horz": {"fill": "FFFFCC"},
    },
    "Table Colorful 3": {
        "borders": {**_outer(_THICK), "insideV": _THIN},
        "fill": "CCFFCC",
        "firstRow": {"fill": _TEAL, "color": _WHITE, "b": True},
        "firstCol": {"fill": "99CC99", "b": True},
    },
    "Table Columns 1": {
        "borders": _tb(_THIN),
        "firstRow": {"b": True, "i": True, "borders": {"bottom": _THIN}},
        "band1Vert": {"fill": _SILVER},
    },
    "Table Columns 2": {
        "borders": _outer(_THIN),
        "firstRow": {"fill": _GRAY, "color": _WHITE, "b": True},
        "band1Vert": {"fill": _SILVER},
        "band2Vert": {"fill": "E0E0E0"},
    },
    "Table Columns 3": {
        "borders": {**_outer(_THICK), "insideV": _THIN},
        "firstRow": {"fill": _NAVY, "color": _WHITE, "b": True},
        "band1Vert": {"fill": "CCCCFF"},
    },
    "Table Columns 4": {
        "borders": _outer(_THIN),
        "firstRow": {"b": True, "borders": {"bottom": _THICK}},
        "band1Vert": {"fill": "FFFFCC"},
        "band2Vert": {"fill": "CCFFFF"},
    },
    "Table Columns 5": {
        "borders": {**_outer(_THIN), "insideV": _THIN},
        "firstRow": {"b": True, "borders": {"bottom": _DOUBLE}},
        "firstCol": {"fill": _SILVER, "b": True},
        "lastRow": {"b": True, "borders": {"top": _THIN}},
    },
    "Table Contemporary": {
        "borders": {"insideH": ("single", 1.5, _WHITE), "insideV": ("single", 1.5, _WHITE)},
        "firstRow": {"fill": _BLACK, "color": _WHITE, "b": True},
        "band1Horz": {"fill": "F2F2F2"},
        "band2Horz": {"fill": "D9D9D9"},
    },
    "Table Elegant": {
        "borders": {**_outer(_DOUBLE), "insideV": _THIN},
        "firstRow": {"b": True, "borders": {"bottom": _THIN}},
    },
    "Table Grid": {"borders": _all(_THIN)},
    "Table Grid 1": {
        "borders": _all(_THIN),
        "firstRow": {"i": True},
        "lastRow": {"b": True},
    },
    "Table Grid 2": {
        "borders": {"insideH": _THIN, "insideV": _THIN},
        "firstRow": {"b": True, "borders": {"bottom": _THIN}},
        "lastRow": {"b": True, "borders": {"top": _THIN}},
    },
    "Table Grid 3": {
        "borders": _all(_THIN),
        "firstRow": {"b": True},
        "firstCol": {"b": True},
    },
    "Table Grid 4": {
        "borders": _all(_THIN),
        "firstRow": {"b": True, "borders": {"bottom": _THICK}},
    },
    "Table Grid 5": {
        "borders": {**_outer(_THICK), "insideH": _THIN, "insideV": _THIN},
        "firstRow": {"b": True},
    },
    "Table Grid 6": {
        "borders": {**_outer(_THICK), "insideH": _THIN, "insideV": _THIN},
        "firstRow": {"b": True, "borders": {"bottom": _THICK}},
        "firstCol": {"b": True, "borders": {"right": _THICK}},
    },
    "Table Grid 7": {
        "borders": _all(_THIN),
        "firstRow": {"b": True, "i": True},
        "firstCol": {"b": True},
        "lastRow": {"b": True},
    },
    "Table Grid 8": {
        "borders": _all(("single", 0.5, _NAVY)),
        "firstRow": {"fill": _NAVY, "color": _WHITE, "b": True},
    },
    "Table List 1": {
        "borders": _tb(_THIN),
        "firstRow": {"b": True, "i": True},
        "band1Horz": {"fill": "FFFFCC"},
    },
    "Table List 2": {
        "borders": _tb(_THICK),
        "firstRow": {"b": True, "borders": {"bottom": _THIN}},
        "band1Horz": {"fill": "CCFFCC"},
    },
    "Table List 3": {
        "borders": _outer(_THIN),
        "firstRow": {"fill": _NAVY, "color": _WHITE, "b": True},
        "band2Horz": {"fill": "CCCCFF"},
    },
    "Table List 4": {
        "borders": {**_outer(_THIN), "insideH": _THIN},
        "firstRow": {"fill": _BLACK, "color": _WHITE, "b": True},
    },
    "Table List 5": {
        "borders": _outer(_THIN),
        "firstRow": {"b": True, "borders": {"bottom": _THIN}},
        "firstCol": {"b": True, "borders": {"right": _THIN}},
    },
    "Table List 6": {
        "borders": _outer(_THIN),
        "firstRow": {"fill": _GRAY, "color": _WHITE, "b": True},
        "band1Horz": {"fill": _SILVER},
    },
    "Table List 7": {
        "borders": _tb(_THIN),
        "firstRow": {"color": _GREEN, "b": True, "borders": {"bottom": _THIN}},
        "band1Horz": {"fill": "CCFFCC"},
        "band2Horz": {"fill": "FFFFFF"},
    },
    "Table List 8": {
        "borders": _outer(_THIN),
        "firstRow": {"fill": _MAROON, "color": _WHITE, "b": True, "i": True},
        "band1Horz": {"fill": "FFCC99"},
    },
    "Table Professional": {
        "borders": _all(_THIN),
        "firstRow": {"fill": _BLACK, "color": _WHITE, "b": True},
    },
    "Table Simple 1": {
        "borders": _tb(_THIN),
        "firstRow": {"borders": {"bottom": _THIN}},
        "lastRow": {"borders": {"top": _THIN}},
    },
    "Table Simple 2": {
        "firstRow": {"b": True, "borders": {"bottom": _THIN}},
        "firstCol": {"borders": {"right": _THIN}},
        "lastRow": {"b": True, "borders": {"top": _THIN}},
    },
    "Table Simple 3": {
        "borders": _outer(_THIN),
        "firstRow": {"fill": _BLACK, "color": _WHITE, "b": True},
    },
    "Table Subtle 1": {
        "borders": _tb(_THIN),
        "firstRow": {"b": True, "borders": {"bottom": _THIN}},
        "firstCol": {"fill": "E6E6E6"},
        "band1Horz": {"fill": "F2F2F2"},
    },
    "Table Subtle 2": {
        "borders": _outer(_THIN),
        "firstRow": {"b": True, "borders": {"bottom": _THIN}},
        "firstCol": {"fill": "CCFFCC", "borders": {"right": _THIN}},
    },
    "Table Theme": {"borders": _all(("single", 0.5, _GRAY))},
    "Table Web 1": {
        "borders": {
            **_outer(("outset", 1.5, _GRAY)),
            "insideH": ("inset", 0.5, _GRAY),
            "insideV": ("inset", 0.5, _GRAY),
        },
    },
    "Table Web 2": {
        "borders": {**_outer(("single", 1.5, _GRAY)), "insideH": _THIN, "insideV": _THIN},
        "firstRow": {"b": True},
    },
    "Table Web 3": {
        "borders": {**_outer(("double", 1.5, _GRAY)), "insideH": _THIN, "insideV": _THIN},
        "fill": "F2F2F2",
    },
}

AUTOFORMAT_STYLE_NAMES: tuple[str, ...] = ("Table Normal", *_SPECS)

_PART_KEYS = (
    "band1Vert",
    "band2Vert",
    "band1Horz",
    "band2Horz",
    "firstCol",
    "lastCol",
    "firstRow",
    "lastRow",
)


def style_id_for(name: str) -> str:
    """Word's styleId for a gallery name: ``"Table Classic 1"`` -> ``"TableClassic1"``."""
    if name == "Table Normal":
        return "TableNormal"
    return name.replace(" ", "")


def gallery_name(style: str) -> str | None:
    """Gallery name for a gallery name or styleId, or None when it is not in the gallery."""
    if style in AUTOFORMAT_STYLE_NAMES:
        return style
    for name in AUTOFORMAT_STYLE_NAMES:
        if style_id_for(name) == style:
            return name
    return None


def _border(b: _Border) -> BorderProperties:
    return BorderProperties(val=b[0], sz=b[1], color=b[2])


def build_table_style(
    name: str,
    *,
    borders: bool = True,
    shading: bool = True,
    font: bool = True,
    color: bool = True,
) -> Style:
    """Build the table :class:`Style` for gallery ``name``.

    The four flags are the dialog's "Formats to apply" boxes. With one switched off the
    style is built without that part and gets its own styleId (``TableClassic1-BSF``),
    so the document's copy of the full style is never altered.
    """
    sid = style_id_for(name)
    if name == "Table Normal":
        return Style(id=sid, name="Normal Table", style_type="table", builtin=False)
    spec = _SPECS[name]
    flags = (borders, shading, font, color)
    if not all(flags):
        sid += "-" + "".join(k for k, on in zip("BSFC", flags, strict=True) if on)
        name = f"{name} ({sid.rsplit('-', 1)[1] or '-'})"

    def part(entry: dict[str, Any]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        tc: dict[str, Any] = {}
        if shading and entry.get("fill"):
            tc["shd"] = ShadingProperties(fill=entry["fill"])
        if borders and entry.get("borders"):
            tc["borders"] = {k: _border(v) for k, v in entry["borders"].items()}
        if tc:
            out["tc_pr"] = tc
        r_pr = RunProperties()
        has_r = False
        if font and entry.get("b"):
            r_pr.b = True
            has_r = True
        if font and entry.get("i"):
            r_pr.i = True
            has_r = True
        if color and entry.get("color"):
            r_pr.color = entry["color"]
            has_r = True
        if has_r:
            out["r_pr"] = r_pr
        return out

    tbl_pr: dict[str, Any] = {}
    if borders and spec.get("borders"):
        tbl_pr["borders"] = {k: _border(v) for k, v in spec["borders"].items()}
    if shading and spec.get("fill"):
        tbl_pr["shd"] = ShadingProperties(fill=spec["fill"])
    r_pr = RunProperties()
    if color and spec.get("color"):
        r_pr.color = spec["color"]
    cond = {k: p for k in _PART_KEYS if k in spec and (p := part(spec[k]))}
    return Style(
        id=sid,
        name=name,
        style_type="table",
        based_on="TableNormal",
        r_pr=r_pr,
        tbl_pr=tbl_pr,
        cond=cond,
        builtin=False,
    )


def ensure_table_style(doc: Any, name: str, **flags: bool) -> str:
    """Add gallery style ``name`` to ``doc.styles`` if missing and return its styleId.

    A style the document itself defines under that id is kept as it is; Quire's own
    empty built-in placeholder (``builtin=True``, e.g. ``TableGrid``) is replaced.
    """
    if name == "Table Normal":
        return "TableNormal"  # the document default table style, never redefined
    style = build_table_style(name, **flags)
    own = doc.styles.get(style.id)
    if own is None or getattr(own, "builtin", False):
        doc.styles[style.id] = style
    return style.id
