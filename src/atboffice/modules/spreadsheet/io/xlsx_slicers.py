# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Excel 2010 slicers: caption, buttons and selection read from the slicer parts.

A slicer sits in the drawing as an ``mc:Choice`` graphic frame that names it; its
caption, button height and column count are in the sheet's ``xl/slicers`` part, and
its buttons come from the slicer cache, whose item indexes point into the shared items
of the pivot cache field the slicer filters. A table slicer's cache instead names a
table column; its buttons are the column's values, filled in once the sheets are read.
"""

from __future__ import annotations

import logging
import re
import zipfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from atboffice.drawing.numfmt import format_value
from atboffice.modules.spreadsheet.calc.coercion import js_date_to_serial
from atboffice.vfs import etree as ET

logger = logging.getLogger(__name__)

SLICER_2010_URI = "http://schemas.microsoft.com/office/drawing/2010/slicer"

_EMU_PER_PX = 9525


@dataclass
class SlicerInfo:
    """What a slicer shows: its caption and buttons (label, selected) in order."""

    caption: str = ""
    items: list[tuple[str, bool]] = field(default_factory=list)
    row_height: int = 25  # button height, px
    columns: int = 1
    show_caption: bool = True
    # Built-in style colours (#RRGGBB by role); empty = Excel's default SlicerStyleLight1.
    colors: dict[str, str] = field(default_factory=dict)
    # (table id, table column id) of a table slicer, whose items come from the table.
    table_source: tuple[int, int] | None = None

    @property
    def filtered(self) -> bool:
        """Some items are cleared, so Excel offers the Clear Filter button."""
        return any(not selected for _label, selected in self.items)


def slicer_style_colors(style: str, theme_colors: Sequence[str] | None) -> dict[str, str]:
    """Colours of a built-in SlicerStyleLight/Other/Dark 1-6 under the workbook theme.

    The number picks the theme accent (Other1/2: the dark text colours). Light styles
    shade the selected buttons with a light tint of it, Dark styles fill them with the
    accent itself and grey the cleared ones. Other or custom names keep the default.
    """
    from atboffice.modules.spreadsheet.models.color_utils import (
        DEFAULT_THEME_COLORS,
        apply_tint,
    )

    m = re.fullmatch(r"SlicerStyle(Light|Other|Dark)([1-6])", style or "")
    if m is None or (m.group(1) == "Light" and m.group(2) == "1"):
        return {}
    theme = list(theme_colors or DEFAULT_THEME_COLORS)
    n = int(m.group(2))
    idx = (1 if n == 1 else 3) if m.group(1) == "Other" else 3 + n
    base = theme[idx] if idx < len(theme) else DEFAULT_THEME_COLORS[idx]
    if m.group(1) == "Dark":
        return {
            "border": apply_tint(base, 0.6),
            "on_fill": base,
            "on_line": base,
            "on_text": "#FFFFFF",
            "off_fill": "#BFBFBF",
            "off_line": "#BFBFBF",
            "off_text": "#404040",
        }
    return {
        "border": "#BFBFBF",
        "on_fill": apply_tint(base, 0.6),
        "on_line": apply_tint(base, 0.4),
        "on_text": "#000000",
        "off_fill": "#FFFFFF",
        "off_line": "#D9D9D9",
        "off_text": "#000000",
    }


def _dxf_color(el: ET.Element | None, theme_colors: Sequence[str]) -> str | None:
    """``rgb`` or ``theme`` + ``tint`` of a colour element as #RRGGBB."""
    from atboffice.modules.spreadsheet.models.color_utils import apply_tint

    if el is None:
        return None
    rgb = _attr(el, "rgb")
    if len(rgb) >= 6:
        return f"#{rgb[-6:]}"
    idx = _int_attr(el, "theme")
    if idx is None or not 0 <= idx < len(theme_colors):
        return None
    try:
        return apply_tint(theme_colors[idx], float(_attr(el, "tint") or 0.0))
    except ValueError:
        logger.debug("Ignoring malformed slicer tint %r", _attr(el, "tint"))
        return theme_colors[idx]


def _dxf_look(dxf: ET.Element | None, theme_colors: Sequence[str]) -> dict[str, str]:
    """Text, fill and line colours one differential format sets."""
    found = {
        "text": _child(_child(dxf, "font"), "color"),
        # a differential pattern fill paints its *background* colour
        "fill": _child(_child(_child(dxf, "fill"), "patternFill"), "bgColor"),
        "line": next(
            (
                color
                for side in ("left", "top", "right", "bottom")
                if (color := _child(_child(_child(dxf, "border"), side), "color")) is not None
            ),
            None,
        ),
    }
    colors = {role: _dxf_color(el, theme_colors) for role, el in found.items()}
    return {role: color for role, color in colors.items() if color}


def custom_slicer_styles(
    zip_file: zipfile.ZipFile, theme_colors: Sequence[str] | None
) -> dict[str, dict[str, str]]:
    """Slicer styles the workbook defines itself, as colours by role (#879).

    Excel's Duplicate Slicer Style writes the frame and header of a style as a
    ``tableStyle`` over the workbook's ``dxfs`` and its buttons as an
    ``x14:slicerStyle`` of the same name over ``x14:dxfs``.
    """
    from atboffice.modules.spreadsheet.models.color_utils import DEFAULT_THEME_COLORS

    root = _xml(zip_file, "xl/styles.xml")
    if root is None:
        return {}
    theme = list(theme_colors or DEFAULT_THEME_COLORS)
    dxfs = _children(_child(root, "dxfs"), "dxf")
    ext_dxfs: list[ET.Element] = []
    button_styles: list[ET.Element] = []
    for ext in _children(_child(root, "extLst"), "ext"):
        ext_dxfs += _children(_child(ext, "dxfs"), "dxf")
        button_styles += _children(_child(ext, "slicerStyles"), "slicerStyle")

    def look(element: ET.Element, formats: list[ET.Element]) -> dict[str, str]:
        i = _int_attr(element, "dxfId")
        return _dxf_look(formats[i], theme) if i is not None and 0 <= i < len(formats) else {}

    out: dict[str, dict[str, str]] = {}
    for style in button_styles:
        colors = out.setdefault(_attr(style, "name"), {})
        for el in _children(_child(style, "slicerStyleElements"), "slicerStyleElement"):
            prefix = {"selectedItemWithData": "on", "unselectedItemWithData": "off"}.get(
                _attr(el, "type")
            )
            if prefix:
                colors.update({f"{prefix}_{k}": v for k, v in look(el, ext_dxfs).items()})
    for style in _children(_child(root, "tableStyles"), "tableStyle"):
        name = _attr(style, "name")
        if name not in out:
            continue  # a style for tables or PivotTables
        for el in _children(style, "tableStyleElement"):
            part = look(el, dxfs)
            if _attr(el, "type") == "wholeTable":
                roles = {"text": "off_text", "fill": "background", "line": "border"}
                for key, role in roles.items():
                    if key in part:
                        out[name].setdefault(role, part[key])
            elif _attr(el, "type") == "headerRow":
                out[name].update({f"header_{k}": v for k, v in part.items()})
    return out


def _local(tag: object) -> str:
    return str(tag).rsplit("}", 1)[-1]


def _children(el: ET.Element | None, name: str) -> list[ET.Element]:
    return [c for c in el if _local(c.tag) == name] if el is not None else []


def _child(el: ET.Element | None, name: str) -> ET.Element | None:
    found = _children(el, name)
    return found[0] if found else None


def _attr(el: ET.Element | None, name: str) -> str:
    if el is None:
        return ""
    for k, v in el.attrib.items():
        if _local(k) == name:
            return str(v)
    return ""


def _xml(zip_file: zipfile.ZipFile, part: str) -> ET.Element | None:
    try:
        return ET.fromstring(zip_file.read(part))
    except (KeyError, ET.ParseError):
        logger.debug("Unreadable slicer part %s", part, exc_info=True)
        return None


def slicer_name(graphic_frame: ET.Element) -> str | None:
    """The slicer name a drawing graphic frame shows, or None for any other frame."""
    gdata = _child(_child(graphic_frame, "graphic"), "graphicData")
    if gdata is None or (gdata.get("uri") or "") != SLICER_2010_URI:
        return None
    slicer = _child(gdata, "slicer")
    return _attr(slicer, "name") or None


def _item_label(item: ET.Element, format_code: str = "General") -> str:
    """The button text of a shared item, in the number format of its cache field."""
    kind, raw = _local(item.tag), _attr(item, "v")
    if kind == "m":
        return "(blank)"
    if kind == "b":
        return "TRUE" if raw in ("1", "true") else "FALSE"
    if kind in ("n", "d") and format_code.lower() != "general":
        try:
            value = float(raw) if kind == "n" else js_date_to_serial(datetime.fromisoformat(raw))
        except ValueError:
            logger.debug("Slicer item %r is not a %s", raw, kind)
            return raw
        shown = format_value(value, format_code)
        # Too narrow a format (negative dates) gives an error: the stored value says more.
        return raw if shown.is_error else shown.text.strip()
    return raw


def _number_formats(zip_file: zipfile.ZipFile, builtin: Mapping[int, str]) -> dict[int, str]:
    """Number format codes by id: Excel's own, then those of ``xl/styles.xml``."""
    codes = dict(builtin)
    root = _xml(zip_file, "xl/styles.xml")
    for el in _children(_child(root, "numFmts"), "numFmt"):
        fmt_id, code = _int_attr(el, "numFmtId"), _attr(el, "formatCode")
        if fmt_id is not None and code:
            codes[fmt_id] = code
    return codes


def _shared_items(
    zip_file: zipfile.ZipFile, cache_part: str, source_name: str, formats: Mapping[int, str]
) -> list[str] | None:
    root = _xml(zip_file, cache_part)
    fields = _child(root, "cacheFields")
    for fld in _children(fields, "cacheField"):
        if _attr(fld, "name") == source_name:
            shared = _child(fld, "sharedItems")
            code = formats.get(_int_attr(fld, "numFmtId") or 0, "General")
            return [_item_label(i, code) for i in shared] if shared is not None else []
    return None


def _pivot_cache_parts(zip_file: zipfile.ZipFile, rels: dict[str, str]) -> dict[str, str]:
    """Pivot cache id -> definition part: workbook.xml ``cacheId`` (extLst included) and
    the 2010 ``x14:pivotCacheDefinition pivotCacheId`` that slicer caches refer to."""
    root = _xml(zip_file, "xl/workbook.xml")
    out: dict[str, str] = {}
    if root is None:
        return out
    for el in root.iter():
        if _local(el.tag) != "pivotCache":
            continue
        cache_id, rid = _attr(el, "cacheId"), _attr(el, "id")
        if cache_id and rid in rels:
            out[cache_id] = rels[rid]
    for part in list(out.values()):
        definition = _xml(zip_file, part)
        for el in definition.iter() if definition is not None else ():
            if _local(el.tag) == "pivotCacheDefinition" and el is not definition:
                pivot_cache_id = _attr(el, "pivotCacheId")
                if pivot_cache_id:
                    out.setdefault(pivot_cache_id, part)
    return out


def _table_source(cache_el: ET.Element) -> tuple[int, int] | None:
    for el in cache_el.iter():
        if _local(el.tag) == "tableSlicerCache":
            table_id, column = _int_attr(el, "tableId"), _int_attr(el, "column")
            if table_id is not None and column is not None:
                return table_id, column
    return None


def fill_table_slicer_items(sheets: Sequence[Any]) -> None:
    """Give each table slicer the values of its table column, sorted as Excel lists them."""
    tables = {t.id: (sheet, t) for sheet in sheets for t in getattr(sheet, "tables", [])}
    for sheet in sheets:
        for obj in getattr(sheet, "drawings", None) or []:
            info = getattr(obj, "slicer", None)
            if info is None or info.items or info.table_source is None:
                continue
            found = tables.get(info.table_source[0])
            if found is None:
                continue
            src, table = found
            col = next(
                (i for i, tc in enumerate(table.columns) if tc.id == info.table_source[1]),
                info.table_source[1] - 1,
            )
            first = table.r1 + table.header_row_count
            last = table.r2 - table.totals_row_count
            values: dict[str, Any] = {}
            for r in range(first, last + 1):
                cell = src.cells.get((r, table.c1 + col))
                value = cell.value if cell is not None else None
                label = "(blank)" if value in (None, "") else str(cell.get_display_value())
                values.setdefault(label, value)
            info.items = [(label, True) for label in sorted(values, key=_item_sort_key)]


def _item_sort_key(label: str) -> tuple[int, float, str]:
    if label == "(blank)":
        return (2, 0.0, "")
    try:
        return (0, float(label), "")
    except ValueError:
        return (1, 0.0, label.casefold())


def _cache_items(
    zip_file: zipfile.ZipFile,
    cache_el: ET.Element,
    pivot_parts: dict[str, str],
    formats: Mapping[int, str],
) -> list[tuple[str, bool]]:
    tabular = _child(_child(cache_el, "data"), "tabular")
    if tabular is None:
        return []
    source = _attr(cache_el, "sourceName")
    part = pivot_parts.get(_attr(tabular, "pivotCacheId"))
    labels = _shared_items(zip_file, part, source, formats) if part else None
    if labels is None:
        return []
    items: list[tuple[str, bool]] = []
    for i in _children(_child(tabular, "items"), "i"):
        try:
            x = int(_attr(i, "x") or "0")
        except ValueError:
            continue
        if 0 <= x < len(labels):
            items.append((labels[x], _attr(i, "s") in ("1", "true")))
    return items


def _int_attr(el: ET.Element | None, name: str) -> int | None:
    """Return an integer attribute, or None when it is missing or not a whole number."""
    raw = _attr(el, name).strip()
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError:
        logger.debug("Ignoring non-integer slicer attribute %s=%r", name, raw)
        return None


def read_slicers(
    zip_file: zipfile.ZipFile,
    slicer_parts: list[str],
    workbook_rels: dict[str, str],
    theme_colors: Sequence[str] | None = None,
    builtin_formats: Mapping[int, str] | None = None,
) -> dict[str, SlicerInfo]:
    """Slicers of one sheet by name, from its ``xl/slicers`` parts.

    ``workbook_rels`` maps the workbook's relationship ids to their parts and
    ``builtin_formats`` the ids of Excel's own number formats to their codes.
    """
    names = zip_file.namelist()
    caches: dict[str, ET.Element] = {}
    for part in names:
        if part.lower().startswith("xl/slicercaches/") and part.endswith(".xml"):
            root = _xml(zip_file, part)
            if root is not None and _attr(root, "name"):
                caches[_attr(root, "name")] = root
    pivot_parts = _pivot_cache_parts(zip_file, workbook_rels)
    own_styles = custom_slicer_styles(zip_file, theme_colors)
    formats = _number_formats(zip_file, builtin_formats or {})
    out: dict[str, SlicerInfo] = {}
    for part in slicer_parts:
        root = _xml(zip_file, part)
        for sl in _children(root, "slicer"):
            name = _attr(sl, "name")
            if not name:
                continue
            info = SlicerInfo(caption=_attr(sl, "caption") or name)
            info.show_caption = _attr(sl, "showCaption") not in ("0", "false")
            style = _attr(sl, "style")
            own = own_styles.get(style)
            info.colors = own if own is not None else slicer_style_colors(style, theme_colors)
            row_height = _int_attr(sl, "rowHeight")
            if row_height is not None:
                info.row_height = max(8, round(row_height / _EMU_PER_PX))
            columns = _int_attr(sl, "columnCount")
            if columns is not None:
                info.columns = max(1, columns)
            cache = caches.get(_attr(sl, "cache"))
            if cache is not None:
                info.items = _cache_items(zip_file, cache, pivot_parts, formats)
                info.table_source = None if info.items else _table_source(cache)
            out[name] = info
    return out
