# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""PowerPoint table styles (``ppt/tableStyles.xml``): catalog, resolution and application.

Port of ``lectern/js/pptx-read.js`` (table styles section). A resolved style is a mapping
``part name -> {"fill": dict | None, "bd": {side: line}, "tx": {"b", "i", "color"}}`` where
the part names follow DrawingML (``wholeTbl``, ``band1H`` ... ``firstRow``) and the sides are
``left/right/top/bottom/insideH/insideV``.

Cells (plain dicts inside ``Shape.tbl["rows"][i]["cells"]``) receive:
``fill`` ``{"t": "solid", "c": str, "a": float}`` or ``{"t": "none"}``; ``bd`` ``{"l"|"r"|"t"|"b":
{"c": str | None, "w": float, "dash": str}}`` (``w == 0`` means "no border"); and ``own``
``{"fill": bool, "bd": [sides]}`` marking properties that came from the cell's own ``tcPr``.
``src`` keeps the loaded ``tcPr`` for saving (:mod:`.source_cells`).
``sty`` holds the text properties the style gave the cell, so another style can take them back.
"""

from __future__ import annotations

import copy
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from atboffice.modules.presentation.models.designs import contrast_ratio
from atboffice.modules.presentation.models.text import TextRun
from atboffice.vfs import etree as ET

ColorFn = Callable[[ET.Element], tuple[str | None, float]]
LineFn = Callable[[ET.Element], dict[str, Any]]
HexFn = Callable[[str], str]

STYLE_PARTS = (
    "wholeTbl",
    "band1H",
    "band2H",
    "band1V",
    "band2V",
    "firstCol",
    "lastCol",
    "firstRow",
    "lastRow",
)

TABLE_GRID = "{5940675A-B579-460E-94D1-54222C63F5DA}"
NO_STYLE_NO_GRID = "{2D5ABB26-0587-4C30-8999-92F81FD0307C}"
#: Medium Style 2 - Accent 1, which PowerPoint gives a new table.
DEFAULT_STYLE = "{5C22544A-7EE6-4342-B048-85BDC9FD1C3A}"
#: Size of table text in PowerPoint's default text style.
TABLE_TEXT_SIZE = 18.0
#: WCAG's limit for large text, which a header row's bold 18 pt is.
MIN_HEADER_CONTRAST = 3.0
MEDIUM_STYLE_2 = {
    DEFAULT_STYLE: "accent1",
    "{21E4AEA4-8DFA-4A89-87EB-49C32662AFE8}": "accent2",
    "{F5AB1C69-6EDB-4FF4-983F-18BD219EF322}": "accent3",
    "{00A15C55-8517-42AA-B614-E9B94910E393}": "accent4",
    "{7DF18680-E054-41AD-8BC1-D1AEF772440D}": "accent5",
    "{93296810-A885-4BE3-A3E7-6D5BEEA58F35}": "accent6",
    "{073A0DAA-6AF3-43AB-8588-CEC1D06C72B9}": "dk1",
}
#: Medium Style 1: lines around the table and between its rows, none between its columns.
MEDIUM_STYLE_1 = {
    "{793D81CF-94F2-401A-BA57-92F5A7B2D0C5}": "dk1",
    "{B301B821-A1FF-4177-AEE7-76D212191A09}": "accent1",
    "{9DCAF9ED-07DC-4A11-8D7F-57B35C25682E}": "accent2",
    "{1FECB4D8-DB02-4DC6-A0A2-4F2EBAE1DC90}": "accent3",
    "{1E171933-4619-4E11-9A3F-F7608DF75F80}": "accent4",
    "{FABFCF23-3B69-468F-B69F-88F6DE6A72F2}": "accent5",
    "{10A1B5D5-9B99-4C35-A422-299274C87663}": "accent6",
}

#: Table-wide options (PowerPoint's Table Style Options).
TABLE_FLAGS = ("firstRow", "lastRow", "firstCol", "lastCol", "bandRow", "bandCol")

#: Left, top, right and bottom margin of a cell that sets none (0.1 and 0.05 inch), in points.
DEFAULT_CELL_MARGINS = (7.2, 3.6, 7.2, 3.6)

_FILL_TAGS = ("noFill", "solidFill", "gradFill", "blipFill", "pattFill", "grpFill")
_CELL_SIDES = (("l", "lnL"), ("r", "lnR"), ("t", "lnT"), ("b", "lnB"))


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _child(elem: ET.Element | None, name: str) -> ET.Element | None:
    if elem is None:
        return None
    for c in elem:
        if _local(c.tag) == name:
            return c
    return None


def normalize_style_id(raw: str | None) -> str:
    return (raw or "").strip().upper()


@dataclass
class TableStyleCatalog:
    """Table styles declared in ``tableStyles.xml``, keyed by upper-cased style id."""

    styles: dict[str, ET.Element] = field(default_factory=dict)
    default_id: str = ""

    @classmethod
    def from_xml(cls, data: bytes | None) -> TableStyleCatalog:
        """Parse ``<a:tblStyleLst>``; raises ``ET.ParseError`` on malformed XML."""
        if not data:
            return cls()
        root = ET.fromstring(data)
        styles = {
            normalize_style_id(st.attrib.get("styleId")): st
            for st in root
            if _local(st.tag) == "tblStyle" and st.attrib.get("styleId")
        }
        return cls(styles=styles, default_id=normalize_style_id(root.attrib.get("def")))


def table_style_id(tbl_pr: ET.Element | None) -> str:
    """Return the ``tableStyleId`` of a ``<a:tblPr>`` (element text or ``val``), or ""."""
    sid = _child(tbl_pr, "tableStyleId")
    if sid is None:
        return ""
    return normalize_style_id(sid.text or sid.attrib.get("val"))


def _fill_from_container(container: ET.Element | None, color_of: ColorFn) -> dict[str, Any] | None:
    """Fill dict from the first DrawingML fill child of ``container`` (None if absent)."""
    if container is None:
        return None
    for c in container:
        tag = _local(c.tag)
        if tag == "noFill":
            return {"t": "none"}
        if tag == "solidFill":
            clr, alpha = color_of(c)
            return {"t": "solid", "c": clr or "#FFFFFF", "a": alpha}
        if tag == "gradFill":
            gs_lst = _child(c, "gsLst")
            first = next(
                (g for g in (gs_lst if gs_lst is not None else []) if _local(g.tag) == "gs"), None
            )
            if first is not None:
                clr, alpha = color_of(first)
                if clr:
                    return {"t": "solid", "c": clr, "a": alpha}
    return None


def parse_cell_properties(
    tc_pr: ET.Element | None, color_of: ColorFn, line_of: LineFn
) -> tuple[dict[str, Any], dict[str, dict[str, Any]], dict[str, Any]]:
    """Return ``(fill, borders, own)`` for a ``<a:tcPr>``."""
    fill = _fill_from_container(tc_pr, color_of)
    bd: dict[str, dict[str, Any]] = {}
    for side, tag in _CELL_SIDES:
        ln = _child(tc_pr, tag)
        if ln is not None:
            bd[side] = line_of(ln)
    own = {"fill": fill is not None, "bd": list(bd)}
    return fill or {"t": "none"}, bd, own


def _style_part(el: ET.Element | None, color_of: ColorFn, line_of: LineFn) -> dict[str, Any] | None:
    if el is None:
        return None
    out: dict[str, Any] = {"fill": None, "bd": {}, "tx": {}}
    ts = _child(el, "tcTxStyle")
    if ts is not None:
        if ts.attrib.get("b"):
            out["tx"]["b"] = ts.attrib["b"] == "on"
        if ts.attrib.get("i"):
            out["tx"]["i"] = ts.attrib["i"] == "on"
        clr, _ = color_of(ts)
        if not clr:
            font_ref = _child(ts, "fontRef")
            if font_ref is not None:
                clr, _ = color_of(font_ref)
        if clr:
            out["tx"]["color"] = clr
    tcs = _child(el, "tcStyle")
    if tcs is not None:
        bdr = _child(tcs, "tcBdr")
        for side in ("left", "right", "top", "bottom", "insideH", "insideV"):
            e = _child(bdr, side)
            if e is None:
                continue
            ln = _child(e, "ln")
            ln_ref = _child(e, "lnRef")
            if ln is not None:
                out["bd"][side] = line_of(ln)
            elif ln_ref is not None:
                clr, _ = color_of(ln_ref)
                out["bd"][side] = {"c": clr or "tx1", "w": 1.0, "dash": "solid"}
        fill = _fill_from_container(_child(tcs, "fill"), color_of)
        if fill is None:
            fill_ref = _child(tcs, "fillRef")
            if fill_ref is not None:
                clr, alpha = color_of(fill_ref)
                if clr:
                    fill = {"t": "solid", "c": clr, "a": alpha}
        out["fill"] = fill
    return out


def _medium_style_1(accent: str, band_color: str) -> dict[str, Any]:
    line = {"c": accent, "w": 1.0, "dash": "solid"}
    paper = {"t": "solid", "c": "lt1", "a": 1.0}
    band = {"fill": {"t": "solid", "c": band_color, "a": 1.0}, "bd": {}, "tx": {}}
    return {
        "wholeTbl": {
            "fill": paper,
            "bd": {s: dict(line) for s in ("left", "right", "top", "bottom", "insideH")},
            "tx": {"color": "dk1"},
        },
        "band1H": band,
        "band1V": copy.deepcopy(band),
        "firstCol": {"fill": None, "bd": {}, "tx": {"b": True}},
        "lastCol": {"fill": None, "bd": {}, "tx": {"b": True}},
        "lastRow": {
            "fill": dict(paper),
            "bd": {"top": {"c": accent, "w": 4.0, "dash": "double", "cmpd": "dbl"}},
            "tx": {"b": True},
        },
        "firstRow": {
            "fill": {"t": "solid", "c": accent, "a": 1.0},
            "bd": {},
            "tx": {"b": True, "color": "lt1"},
        },
    }


def _unknown_style() -> dict[str, Any]:
    """What a style nobody describes looks like: no fills, lines around and between rows."""
    line = {"c": "tx1", "w": 1.0, "dash": "solid"}
    sides = {s: dict(line) for s in ("left", "right", "top", "bottom", "insideH")}
    return {"wholeTbl": {"fill": None, "bd": sides, "tx": {"color": "tx1"}}}


def builtin_style(
    style_id: str, scheme_hex: HexFn, tint: Callable[[str, float], str]
) -> dict[str, Any] | None:
    """Synthesize parts for the built-in styles PowerPoint does not always write out."""
    if style_id == TABLE_GRID:
        b = {"c": "tx1", "w": 1.0, "dash": "solid"}
        sides = {s: dict(b) for s in ("left", "right", "top", "bottom", "insideH", "insideV")}
        return {"wholeTbl": {"fill": None, "bd": sides, "tx": {"color": "tx1"}}}
    if style_id == NO_STYLE_NO_GRID:
        return {"wholeTbl": {"fill": None, "bd": {}, "tx": {"color": "tx1"}}}
    if style_id in MEDIUM_STYLE_1:
        accent = MEDIUM_STYLE_1[style_id]
        return _medium_style_1(accent, tint(scheme_hex(accent), 20000))
    if style_id not in MEDIUM_STYLE_2:
        return None
    accent = MEDIUM_STYLE_2[style_id]
    base = scheme_hex(accent)
    thin = {"c": "lt1", "w": 1.0, "dash": "solid"}
    thick = {"c": "lt1", "w": 3.0, "dash": "solid"}

    def strong(bd: dict[str, Any]) -> dict[str, Any]:
        return {
            "fill": {"t": "solid", "c": accent, "a": 1.0},
            "bd": bd,
            "tx": {"b": True, "color": "lt1"},
        }

    band = {"fill": {"t": "solid", "c": tint(base, 40000), "a": 1.0}, "bd": {}, "tx": {}}
    return {
        "wholeTbl": {
            "fill": {"t": "solid", "c": tint(base, 20000), "a": 1.0},
            "bd": {s: dict(thin) for s in ("left", "right", "top", "bottom", "insideH", "insideV")},
            "tx": {"color": "dk1"},
        },
        "band1H": band,
        "band1V": copy.deepcopy(band),
        "firstCol": strong({}),
        "lastCol": strong({}),
        "lastRow": strong({"top": thick}),
        "firstRow": strong({"bottom": thick}),
    }


def resolve_style_parts(
    style_id: str,
    catalog: TableStyleCatalog,
    color_of: ColorFn,
    line_of: LineFn,
    scheme_hex: HexFn,
    tint: Callable[[str, float], str],
) -> dict[str, Any] | None:
    """Resolve a style id: catalog → built-in → plain lines; None without an id.

    The catalog's default style is for new tables; PowerPoint does not give it to a table
    that names a style the file lacks (#1212).
    """
    if not style_id:
        return None
    el = catalog.styles.get(style_id)
    if el is None:
        return builtin_style(style_id, scheme_hex, tint) or _unknown_style()
    parts: dict[str, Any] = {}
    for name in STYLE_PARTS:
        part = _style_part(_child(el, name), color_of, line_of)
        if part is not None:
            parts[name] = part
    return parts


def apply_table_style(
    rows: list[dict[str, Any]], n_cols: int, parts: dict[str, Any], flags: dict[str, bool]
) -> None:
    """Apply resolved style ``parts`` to cell dicts in place (cell-own values win)."""
    n_rows = len(rows)
    if n_rows == 0 or n_cols <= 0:
        return
    r0 = 1 if flags.get("firstRow") else 0
    r1 = n_rows - 1 - (1 if flags.get("lastRow") else 0)
    c0 = 1 if flags.get("firstCol") else 0
    c1 = n_cols - 1 - (1 if flags.get("lastCol") else 0)
    for r in range(n_rows):
        cells = rows[r].get("cells", [])
        for c in range(min(n_cols, len(cells))):
            cell = cells[c]
            regions: list[tuple[str, int, int, int, int]] = [
                ("wholeTbl", 0, n_rows - 1, 0, n_cols - 1)
            ]
            if flags.get("bandCol") and c0 <= c <= c1:
                regions.append(("band1V" if (c - c0) % 2 == 0 else "band2V", 0, n_rows - 1, c, c))
            if flags.get("bandRow") and r0 <= r <= r1:
                regions.append(("band1H" if (r - r0) % 2 == 0 else "band2H", r, r, 0, n_cols - 1))
            if flags.get("lastCol") and c == n_cols - 1:
                regions.append(("lastCol", 0, n_rows - 1, c, c))
            if flags.get("firstCol") and c == 0:
                regions.append(("firstCol", 0, n_rows - 1, 0, 0))
            if flags.get("lastRow") and r == n_rows - 1:
                regions.append(("lastRow", r, r, 0, n_cols - 1))
            if flags.get("firstRow") and r == 0:
                regions.append(("firstRow", 0, 0, 0, n_cols - 1))

            # A merged cell ends where its last column and row do.
            c_end, r_end = c + int(cell.get("gs") or 1) - 1, r + int(cell.get("rs") or 1) - 1
            fill: dict[str, Any] | None = None
            bd: dict[str, dict[str, Any]] = {}
            tx: dict[str, Any] = {}
            for name, ra, rb, ca, cb in regions:
                part = parts.get(name)
                if not part:
                    continue
                if part.get("fill"):
                    fill = part["fill"]
                tx.update(part.get("tx") or {})
                pbd = part.get("bd") or {}
                for key, outer, inner, edge in (
                    ("l", "left", "insideV", c == ca),
                    ("r", "right", "insideV", c_end >= cb),
                    ("t", "top", "insideH", r == ra),
                    ("b", "bottom", "insideH", r_end >= rb),
                ):
                    line = pbd.get(outer if edge else inner)
                    if line:
                        bd[key] = line

            own = cell.setdefault("own", {"fill": False, "bd": []})
            if not own.get("fill") and fill:
                cell["fill"] = copy.deepcopy(fill)
            cell_bd = cell.setdefault("bd", {})
            for key, line in bd.items():
                if key not in own.get("bd", []):
                    cell_bd[key] = copy.deepcopy(line)
            before = cell.get("sty") or {}
            if tx != before:
                _remove_text_style(cell.get("tx"), before)
                _apply_text_style(cell.get("tx"), tx)
                cell["sty"] = tx


def readable_style(color_of: HexFn) -> str:
    """The first Medium Style 2 whose header shows its white text; ``color_of`` gives hex.

    That is PowerPoint's default (Accent 1) on Office themes. The accent 1 of older designs
    is often too pale for white text, and the next accents are tried.
    """
    text = color_of("lt1")
    for style_id, accent in MEDIUM_STYLE_2.items():
        if contrast_ratio(text, color_of(accent)) >= MIN_HEADER_CONTRAST:
            return style_id
    return DEFAULT_STYLE


def style_new_table(tbl: dict[str, Any], style_id: str = DEFAULT_STYLE) -> None:
    """Give an in-app table built-in style ``style_id``, with a header row and banded rows."""
    tbl["style_id"] = style_id
    tbl.update(firstRow=True, bandRow=True)
    restyle(tbl)


def restyle(tbl: dict[str, Any]) -> bool:
    """Lay the table's style out over its cells again, after its style, options or grid changed.

    Fills, borders and text formatting a cell owns stay. Returns False, changing nothing,
    for a style that only the file's ``tableStyles.xml`` describes.
    """
    style_id = normalize_style_id(tbl.get("style_id"))
    parts: dict[str, Any] | None = {}
    if style_id:
        # Colours stay theme slots with their tint, so the table follows a theme change.
        parts = builtin_style(style_id, lambda slot: slot, lambda c, v: f"{c}|tint={v:g}")
    if parts is None:
        return False
    rows = tbl.get("rows") or []
    for row in rows:
        for cell in row.get("cells") or []:
            own = cell.get("own")
            if own is None:
                own = {"fill": bool(cell.get("fill")), "bd": list(cell.get("bd") or {})}
                cell["own"] = own
            if not own.get("fill"):
                cell["fill"] = {"t": "none"}
            kept = own.get("bd") or []
            cell["bd"] = {k: v for k, v in (cell.get("bd") or {}).items() if k in kept}
            for para in getattr(cell.get("tx"), "paragraphs", None) or []:
                if not para.runs:  # text typed here later takes the style from this run
                    size = float(para.end_props.get("sz") or TABLE_TEXT_SIZE)
                    para.runs.append(TextRun(text="", size=size))
    flags = {k: bool(tbl.get(k)) for k in TABLE_FLAGS}
    if not any(k in tbl for k in TABLE_FLAGS):
        flags.update(firstRow=True, bandRow=True)  # what the writer saves for such a table
    n_cols = len(tbl.get("cols") or []) or max((len(r.get("cells") or []) for r in rows), default=0)
    apply_table_style(rows, n_cols, parts, flags)
    return True


def _remove_text_style(text_body: Any, tx: dict[str, Any]) -> None:
    """Undo :func:`_apply_text_style` where the text still looks as the style left it."""
    for para in getattr(text_body, "paragraphs", None) or []:
        for run in para.runs:
            if tx.get("color") and run.color == tx["color"]:
                run.color, run.alpha = None, 1.0
            if tx.get("b"):
                run.bold = False
            if tx.get("i"):
                run.italic = False


def _apply_text_style(text_body: Any, tx: dict[str, Any]) -> None:
    if text_body is None or not tx:
        return
    color = tx.get("color")
    for para in getattr(text_body, "paragraphs", []):
        for run in para.runs:
            if run.color is None and color:
                run.color = color
            # The style can only turn bold and italic on; b="0" on the run keeps it off.
            if tx.get("b") and not run.bold_off:
                run.bold = True
            if tx.get("i"):
                run.italic = True
