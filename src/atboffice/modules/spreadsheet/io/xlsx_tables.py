# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Read and write Excel tables (``xl/tables/table*.xml``), read custom ``<tableStyles>``.

Port of ``ledger/js/xlsx-read.js`` ``readTable`` and the ``tableStyles`` branch of
``readStyles``. Table parts of the opened file are carried verbatim by the writer through
the source package; :func:`table_part_xml` writes the tables made in Ledger.
"""

from __future__ import annotations

import logging
import re
import zipfile
from collections.abc import Sequence
from typing import Any

from lxml import etree as LET

from atboffice.modules.spreadsheet.calc.references import cell_name, parse_range
from atboffice.modules.spreadsheet.models.sheet_model import (
    SheetDataModel,
    Table,
    TableColumn,
    TableStyleInfo,
)
from atboffice.modules.spreadsheet.models.table_style import resolve_table_style
from atboffice.vfs import etree as ET

_NS_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
logger = logging.getLogger(__name__)

_R_ID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"


def _int(el: ET.Element, name: str, default: int) -> int:
    try:
        return int(el.get(name, default))
    except (TypeError, ValueError):
        return default


def _bool(el: ET.Element, name: str, default: bool = False) -> bool:
    v = el.get(name)
    if v is None:
        return default
    return v.lower() in ("1", "true")


def parse_table_styles(styles_root: ET.Element | None) -> list[dict[str, Any]]:
    """Custom ``<tableStyle>`` definitions.

    Returns ``[{name, pivot, table, elements: [{type, dxf_id}]}]``.
    """
    if styles_root is None:
        return []
    ts_el = styles_root.find("{*}tableStyles")
    if ts_el is None:
        return []
    out: list[dict[str, Any]] = []
    for st in ts_el.findall("{*}tableStyle"):
        name = st.get("name")
        if not name:
            continue
        out.append(
            {
                "name": name,
                "pivot": st.get("pivot") != "0",
                "table": st.get("table") != "0",
                "elements": [
                    {"type": e.get("type", ""), "dxf_id": _int(e, "dxfId", -1)}
                    for e in st.findall("{*}tableStyleElement")
                ],
            }
        )
    return out


def parse_table_part(
    content: bytes,
    part: str,
    index: int,
    theme_colors: Sequence[str] | None = None,
    custom_styles: Sequence[dict[str, Any]] | None = None,
    dxfs: Sequence[dict[str, Any]] | None = None,
) -> Table | None:
    """Parse one table part; returns None when the part or its ``ref`` is unusable."""
    try:
        root = ET.fromstring(content)
    except ET.ParseError:
        logger.warning("Skipping malformed table part %s", part)
        return None
    ref = root.get("ref") or ""
    rg = parse_range(ref) if ref else None
    if rg is None:
        logger.warning("Skipping table part %s with invalid ref %r", part, ref)
        return None

    name = root.get("name") or root.get("displayName") or f"Table{index}"
    table = Table(
        id=_int(root, "id", index),
        name=name,
        display_name=root.get("displayName") or name,
        ref=ref,
        r1=rg["r1"],
        c1=rg["c1"],
        r2=rg["r2"],
        c2=rg["c2"],
        header_row_count=_int(root, "headerRowCount", 1),
        totals_row_count=_int(root, "totalsRowCount", 0),
        has_auto_filter=root.find("{*}autoFilter") is not None,
        part=part,
    )
    af_el = root.find("{*}autoFilter")
    for fc in af_el.findall("{*}filterColumn") if af_el is not None else ():
        col_id = _int(fc, "colId", -1)
        if fc.get("hiddenButton") in ("1", "true") or fc.get("showButton") in ("0", "false"):
            table.hidden_buttons.add(col_id)
        if len(fc):  # <filters>, <customFilters>, <top10>, <dynamicFilter>, …
            table.filtered_columns.add(col_id)
    for cond in af_el.findall("{*}sortState/{*}sortCondition") if af_el is not None else ():
        crg = parse_range(cond.get("ref") or "")
        if crg is not None and cond.get("sortBy") in (None, "value"):
            table.sorted_columns[crg["c1"] - rg["c1"]] = cond.get("descending") in ("1", "true")
    cols_el = root.find("{*}tableColumns")
    if cols_el is not None:
        for i, col in enumerate(cols_el.findall("{*}tableColumn"), start=1):
            table.columns.append(
                TableColumn(
                    id=_int(col, "id", i),
                    name=_unescaped(col.get("name", "")),
                    totals_row_function=col.get("totalsRowFunction"),
                    totals_row_label=col.get("totalsRowLabel"),
                )
            )
    si = root.find("{*}tableStyleInfo")
    if si is not None:
        table.style_info = TableStyleInfo(
            name=si.get("name") or "",
            show_first_column=_bool(si, "showFirstColumn"),
            show_last_column=_bool(si, "showLastColumn"),
            show_row_stripes=_bool(si, "showRowStripes"),
            show_column_stripes=_bool(si, "showColumnStripes"),
        )
        table.spec = resolve_table_style(table.style_info.name, theme_colors, custom_styles, dxfs)
    return table


def parse_worksheet_tables(
    zip_file: zipfile.ZipFile,
    ws_root: ET.Element,
    sheet: SheetDataModel,
    sheet_rels: dict[str, tuple[str, str]],
    theme_colors: Sequence[str] | None = None,
    custom_styles: Sequence[dict[str, Any]] | None = None,
    dxfs: Sequence[dict[str, Any]] | None = None,
) -> None:
    """Read every ``<tablePart r:id>`` of a worksheet into ``sheet.tables``."""
    parts_el = ws_root.find("{*}tableParts")
    if parts_el is None:
        return
    names = zip_file.namelist()
    for tp in parts_el.findall("{*}tablePart"):
        rel = sheet_rels.get(tp.get(_R_ID) or "")
        if rel is None or rel[1] not in names:
            continue
        try:
            content = zip_file.read(rel[1])
        except (KeyError, zipfile.BadZipFile, OSError):
            logger.warning("Skipping unreadable table part %s", rel[1])
            continue
        table = parse_table_part(
            content,
            rel[1],
            len(sheet.tables) + 1,
            theme_colors,
            custom_styles,
            dxfs,
        )
        if table is not None:
            sheet.tables.append(table)


def table_part_xml(table: Table, sheet: SheetDataModel, table_id: int, name: str) -> bytes:
    """``xl/tables/tableN.xml`` for a table made in Ledger."""
    from atboffice.modules.spreadsheet.tools.tables import unique_name

    ref = f"{cell_name(table.r1, table.c1)}:{cell_name(table.r2, table.c2)}"
    root = LET.Element(f"{{{_NS_MAIN}}}table", nsmap={None: _NS_MAIN})
    for key, value in (("id", table_id), ("name", name), ("displayName", name), ("ref", ref)):
        root.set(key, str(value))
    if not table.header_row_count:
        root.set("headerRowCount", "0")
    if table.totals_row_count:
        root.set("totalsRowCount", str(table.totals_row_count))
    else:
        root.set("totalsRowShown", "0")
    if table.has_auto_filter and table.header_row_count:
        last = table.r2 - table.totals_row_count
        LET.SubElement(root, f"{{{_NS_MAIN}}}autoFilter").set(
            "ref", f"{cell_name(table.r1, table.c1)}:{cell_name(last, table.c2)}"
        )
    columns = LET.SubElement(root, f"{{{_NS_MAIN}}}tableColumns")
    taken: set[str] = set()
    old = list(table.columns)
    for i, c in enumerate(range(table.c1, table.c2 + 1)):
        # Excel repairs a file whose column names differ from the headings in the cells.
        shown = sheet.get_cell_value(table.r1, c) if table.header_row_count else None
        heading = str(shown) if shown not in (None, "") else old[i].name if i < len(old) else ""
        column = LET.SubElement(columns, f"{{{_NS_MAIN}}}tableColumn")
        column.set("id", str(i + 1))
        column.set("name", unique_name(heading or f"Column{i + 1}", taken).replace("\n", "_x000a_"))
        if i < len(old) and old[i].totals_row_label:
            column.set("totalsRowLabel", str(old[i].totals_row_label))
        if i < len(old) and old[i].totals_row_function:
            column.set("totalsRowFunction", str(old[i].totals_row_function))
    columns.set("count", str(len(columns)))
    info = table.style_info
    if info is not None:
        style = LET.SubElement(root, f"{{{_NS_MAIN}}}tableStyleInfo")
        if info.name:
            style.set("name", info.name)
        for key, on in (
            ("showFirstColumn", info.show_first_column),
            ("showLastColumn", info.show_last_column),
            ("showRowStripes", info.show_row_stripes),
            ("showColumnStripes", info.show_column_stripes),
        ):
            style.set(key, "1" if on else "0")
    return LET.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)


def patch_table_part(data: bytes, table: Table, sheet: SheetDataModel) -> bytes | None:
    """A table part of the source file brought in line with ``table``, or None when it is.

    Covers the name, the range (moved by inserted rows, or resized), the header row and the
    columns. Everything the model does not know, such as column formulas and extensions,
    stays in place.
    """
    try:
        root = LET.fromstring(data)
    except LET.XMLSyntaxError:
        logger.warning("Table part is not well-formed XML; its changes were not saved")
        return None
    ns = root.nsmap.get(root.prefix) or _NS_MAIN
    before = LET.tostring(root)

    def put(el: LET._Element, key: str, value: str, default: str | None = None) -> None:
        if el.get(key, default) != value:
            el.set(key, value)

    display = table.display_name or table.name
    if root.get("displayName") != display:  # renamed; a file's own two names may differ
        root.set("name", table.name)
        root.set("displayName", display)
    put(root, "ref", f"{cell_name(table.r1, table.c1)}:{cell_name(table.r2, table.c2)}")
    put(root, "headerRowCount", str(table.header_row_count), "1")
    if sheet.dirty or len(root.findall(f"{{{ns}}}tableColumns/*")) != table.c2 - table.c1 + 1:
        _patch_columns(root, ns, table, sheet)

    af = root.find(f"{{{ns}}}autoFilter")
    if table.header_row_count and table.has_auto_filter:
        last = table.r2 - table.totals_row_count
        ref = f"{cell_name(table.r1, table.c1)}:{cell_name(last, table.c2)}"
        if af is None:
            af = LET.Element(f"{{{ns}}}autoFilter")
            root.insert(0, af)
        elif _width(af.get("ref")) != table.c2 - table.c1 + 1:
            for child in list(af):  # its filters name columns by position
                af.remove(child)
        put(af, "ref", ref)
    elif af is not None and not table.header_row_count:
        root.remove(af)
    if LET.tostring(root) == before:
        return None
    return LET.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)


# Excel writes control characters, such as the line break in a heading, as _x000a_.
_ESCAPE = re.compile(r"_x([0-9a-fA-F]{4})_")
_CONTROL = re.compile(r"[\x00-\x1f]")


def _unescaped(name: str) -> str:
    return _ESCAPE.sub(lambda m: chr(int(m[1], 16)), name)


def _width(ref: str | None) -> int:
    rg = parse_range(ref or "")
    return rg["c2"] - rg["c1"] + 1 if rg is not None else 0


def _patch_columns(root: LET._Element, ns: str, table: Table, sheet: SheetDataModel) -> None:
    """Columns of ``table``: known ones keep their element, new ones get a plain one."""
    from atboffice.modules.spreadsheet.tools.tables import unique_name

    holder = root.find(f"{{{ns}}}tableColumns")
    if holder is None:
        return
    old = holder.findall(f"{{{ns}}}tableColumn")
    width = table.c2 - table.c1 + 1
    names: list[str] = []
    for i in range(width):
        shown = sheet.get_cell_value(table.r1, table.c1 + i) if table.header_row_count else None
        same = i < len(old) and len(old) == width
        # Numbers and dates in a heading are text in the part; only text is compared.
        if isinstance(shown, str) and shown.strip():
            names.append(shown)
        elif shown not in (None, "") and same:
            names.append(_unescaped(old[i].get("name", "")))
        elif shown not in (None, ""):
            names.append(sheet.get_formatted_text(table.r1, table.c1 + i))
        elif i < len(table.columns) and len(table.columns) == width:
            names.append(table.columns[i].name)
        else:
            names.append(_unescaped(old[i].get("name", "")) if same else f"Column{i + 1}")
    by_name = {_unescaped(el.get("name", "")).lower(): el for el in reversed(old)}
    by_id = {el.get("id"): el for el in old}
    ids = [int(el.get("id", "0")) for el in old if (el.get("id") or "").isdigit()]
    next_id = max(ids, default=0) + 1
    taken: set[str] = set()
    used: set[int] = set()
    columns: list[LET._Element] = []
    for i, name in enumerate(names):
        el = old[i] if len(old) == width else by_name.get(name.lower())
        if el is None and len(table.columns) == width:
            el = by_id.get(str(table.columns[i].id))
        if el is None or id(el) in used:
            el = LET.Element(f"{{{ns}}}tableColumn")
            el.set("id", str(next_id))
            next_id += 1
        used.add(id(el))
        final = unique_name(name, taken)
        if _unescaped(el.get("name", "")) != final:
            el.set("name", _CONTROL.sub(lambda m: f"_x{ord(m[0]):04x}_", final))
        columns.append(el)
    if columns != old:
        for el in old:
            holder.remove(el)
        holder.extend(columns)
    if holder.get("count") != str(width):
        holder.set("count", str(width))
