# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Fill in PivotTables a workbook leaves to be calculated on opening (#1411).

Some programs write a PivotTable without its cells and mark the cache
``refreshOnLoad``: Excel then calculates the report from its source range. This does the
same for reports in tabular form with one value field and at most one column field. Any
other report (OLAP, grouped or calculated fields, other forms) stays empty, as before.
The pivot parts of the file are only read.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from atboffice.core.i18n import safe_tr
from atboffice.modules.spreadsheet.calc.coercion import to_str
from atboffice.modules.spreadsheet.calc.pivots import (
    PivotCalculationEngine,
    PivotFieldSpec,
    PivotGridResult,
    PivotLayoutSpec,
    PivotValueSpec,
    _PivotColSlice,
    _PivotRowEntry,
    aggregate_values,
)
from atboffice.modules.spreadsheet.calc.references import MAXC, MAXR, parse_range, range_name
from atboffice.modules.spreadsheet.io.xlsx_pivot_view import (
    _DATA_FIELD,
    _child,
    _children,
    _flag,
    _int,
    parse_pivot_view,
)
from atboffice.vfs import etree as ET

if TYPE_CHECKING:
    from atboffice.modules.spreadsheet.models.pivot_model import PivotCache, PivotTable
    from atboffice.modules.spreadsheet.models.sheet_model import SheetDataModel
    from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel

logger = logging.getLogger(__name__)

_FUNCTIONS = ("sum", "count", "average", "max", "min", "product", "countNums")
# Attributes of a pivotField that ask for other subtotals than the automatic one.
_OWN_SUBTOTALS = ("sum", "countA", "avg", "max", "min", "product", "count", "stdDev", "var")


class _Unsupported(Exception):
    """This report is not one that can be calculated here."""


def _need(condition: bool, reason: str) -> None:
    if not condition:
        raise _Unsupported(reason)


@dataclass
class _Report:
    """What the definition of a PivotTable and its cache say."""

    layout: PivotLayoutSpec
    data_caption: str
    root: ET.Element
    pages: list[str] = field(default_factory=list)  # what each report filter shows
    labels: dict[tuple[int, str], Any] = field(default_factory=dict)  # (column, key) -> value


def _same(value: Any) -> Any:
    """``value`` as items are told apart: 1 and 1.0 are one item, as are "a" and "A"."""
    try:
        return float(value)
    except (TypeError, ValueError):
        return str(value).strip().lower()


def _source(
    cache: PivotCache, workbook: WorkbookModel
) -> tuple[ET.Element, SheetDataModel, tuple[int, int, int, int]]:
    """The cache definition, its source sheet and range, if the report waits for them."""
    _need(bool(cache.raw_bytes) and not cache.opaque, "no cache definition")
    root = ET.fromstring(cache.raw_bytes or b"")
    _need(_flag(root, "refreshOnLoad", False) or _flag(root, "invalid", False), "up to date")
    kind = _child(root, "cacheSource")
    source = _child(kind, "worksheetSource")
    _need(kind is not None and kind.get("type") == "worksheet", "not from a worksheet")
    _need(source is not None, "not from a worksheet")
    assert source is not None
    _need(not any(str(k).endswith("}id") for k in source.attrib), "from another workbook")
    sheet = workbook.get_sheet_by_name(source.get("sheet") or "")
    area = parse_range(source.get("ref") or "")
    _need(sheet is not None and area is not None, "the source is no range of this workbook")
    assert sheet is not None and area is not None
    return root, sheet, (area["r1"], area["c1"], area["r2"], area["c2"])


def _values(sheet: SheetDataModel, rect: tuple[int, int, int, int], col: int) -> dict[str, Any]:
    """The items of a source column by the key the calculation gives them."""
    out: dict[str, Any] = {}
    for r in range(rect[0] + 1, rect[2] + 1):
        cell = sheet.cells.get((r, col))
        value = cell.value if cell is not None else None
        text = isinstance(value, str) and bool(value.strip())
        number = isinstance(value, (int, float)) and not isinstance(value, bool)
        _need(text or number, "a blank, a logical value or an error as an item")
        _need(text or cell is None or cell.format_code == "General", "formatted numbers as items")
        out.setdefault(str(value), value)
    _need(len({_same(v) for v in out.values()}) == len(out), "items that only differ in case")
    return out


def _stored_items(
    pivot_field: ET.Element | None, cache_field: ET.Element
) -> list[tuple[Any, bool]]:
    """(item as :func:`_same` gives it, whether it is hidden) in the order of the file."""
    values = _child(cache_field, "sharedItems")
    shared = [el.get("v") for el in values] if values is not None else []
    out = []
    for item in _children(_child(pivot_field, "items"), "item"):
        if item.get("t", "data") != "data":
            continue
        _need(item.get("n") is None and _flag(item, "sd", True), "renamed or collapsed items")
        index = _int(item, "x", -1)
        _need(0 <= index < len(shared), "an item the cache does not hold")
        out.append((_same(shared[index]), _flag(item, "h", False)))
    return out


def _axis_field(
    index: int, col: int, fields: list[ET.Element], cache_fields: list[ET.Element], keys: list[str]
) -> PivotFieldSpec:
    """A row or column field: its caption, the order of its items and those it shows."""
    el, cached = fields[index], cache_fields[index]
    _need(not _flag(el, "compact", True) or not _flag(el, "outline", True), "compact form")
    _need(not _flag(el, "outline", True), "outline form")
    _need(not _flag(el, "showAll", True), "items without data")
    _need(not _flag(el, "insertBlankRow", False), "blank rows")
    _need(not _flag(el, "autoShow", False), "only the top items")
    _need(not any(_flag(el, f"{name}Subtotal", False) for name in _OWN_SUBTOTALS), "subtotals")
    spec = PivotFieldSpec(
        col_idx=col,
        name=el.get("name") or cached.get("name") or "",
        show_subtotal=_flag(el, "defaultSubtotal", True),
    )
    stored = _stored_items(el, cached)
    hidden = {item for item, is_hidden in stored if is_hidden}
    if hidden:
        spec.selected_values = {key for key in keys if _same(key) not in hidden}
    natural = sorted(keys, key=lambda key: (isinstance(_same(key), str), _same(key)))
    if el.get("sortType") == "descending":
        natural.reverse()
    elif el.get("sortType") != "ascending":  # by hand; new items come last
        places = {item: i for i, (item, _hidden) in enumerate(stored)}
        natural.sort(key=lambda key: places.get(_same(key), len(places)))
    spec.item_order = natural
    return spec


def _read_report(
    table: PivotTable,
    cache_root: ET.Element,
    sheet: SheetDataModel,
    rect: tuple[int, int, int, int],
) -> _Report:
    root = ET.fromstring(table.raw_bytes or b"")
    fields = _children(_child(root, "pivotFields"), "pivotField")
    cache_fields = _children(_child(cache_root, "cacheFields"), "cacheField")
    r1, c1, r2, c2 = rect
    _need(len(fields) == len(cache_fields) == c2 - c1 + 1, "other fields than the source")
    _need(r1 < r2 <= max((r for r, _c in sheet.cells), default=-1), "blank rows in the source")
    waiting = any(
        cell.formula and cell.value is None
        for (r, c), cell in sheet.cells.items()
        if r1 <= r <= r2 and c1 <= c <= c2
    )
    _need(not waiting, "source formulas without results")
    for i, cached in enumerate(cache_fields):
        _need(_child(cached, "fieldGroup") is None, "grouped fields")
        _need(cached.get("formula") is None, "calculated fields")
        head = sheet.get_cell_value(r1, c1 + i)
        _need(to_str(head).strip() == (cached.get("name") or "").strip(), "other headers")
    for name in ("filters", "calculatedItems", "calculatedMembers"):
        _need(_child(root, name) is None, name)
    _need(not _flag(root, "gridDropZones", False), "the classic form")
    _need(_flag(root, "showHeaders", True), "hidden headers")

    rows = [_int(f, "x") for f in _children(_child(root, "rowFields"), "field")]
    cols = [_int(f, "x") for f in _children(_child(root, "colFields"), "field")]
    data = _children(_child(root, "dataFields"), "dataField")
    page_fields = _children(_child(root, "pageFields"), "pageField")
    pages = [_int(f, "fld", -1) for f in page_fields]
    _need(bool(rows) and len(cols) <= 1 and len(data) == 1, "another number of fields")
    _need(all(0 <= f < len(fields) and f != _DATA_FIELD for f in rows + cols + pages), "fields")
    value, value_index = data[0], _int(data[0], "fld", -1)
    _need(0 <= value_index < len(fields), "fields")
    function = value.get("subtotal") or "sum"
    _need(function in _FUNCTIONS and value.get("showDataAs", "normal") == "normal", "the values")
    _need(_child(value, "extLst") is None, "the values")
    if function != "count":
        for r in range(r1 + 1, r2 + 1):  # Excel passes by text that looks like a number
            _need(not isinstance(sheet.get_cell_value(r, c1 + value_index), str), "text values")

    items = {f: _values(sheet, rect, c1 + f) for f in {*rows, *cols, *pages}}

    def axis(index: int) -> PivotFieldSpec:
        return _axis_field(index, c1 + index, fields, cache_fields, list(items[index]))

    caption = value.get("name") or cache_fields[value_index].get("name") or ""
    report = _Report(
        PivotLayoutSpec(
            source_sheet=sheet.name,
            source_range=rect,
            rows=[axis(f) for f in rows],
            columns=[axis(f) for f in cols],
            values=[PivotValueSpec(c1 + value_index, caption, function, caption)],
            # The totals of the rows stand in a column, those of the columns in a row.
            show_grand_total_cols=_flag(root, "rowGrandTotals", True),
            show_grand_total_rows=_flag(root, "colGrandTotals", True),
            target_sheet=table.sheet_name,
            name=table.name,
        ),
        caption,
        root,
        labels={(c1 + f, key): v for f, found in items.items() for key, v in found.items()},
    )
    for f, page in zip(pages, page_fields, strict=True):
        stored = _stored_items(fields[f], cache_fields[f])
        _need(not any(hidden for _item, hidden in stored), "several items of a report filter")
        name = fields[f].get("name") or cache_fields[f].get("name") or ""
        spec = PivotFieldSpec(col_idx=c1 + f, name=name)
        shown = safe_tr("(全部)")
        if page.get("item") is not None:
            index = _int(page, "item", -1)
            _need(0 <= index < len(stored), "the item of a report filter")
            spec.selected_values = {k for k in items[f] if _same(k) == stored[index][0]}
            _need(bool(spec.selected_values), "the item of a report filter")
            shown = to_str(items[f][next(iter(spec.selected_values))])
        report.layout.filters.append(spec)
        report.pages.append(shown)
    return report


def _bucket(
    result: PivotGridResult, entry: _PivotRowEntry, column: _PivotColSlice | None
) -> list[Any] | None:
    """The source values behind a cell; without a ``column`` field those of the whole row."""
    across = column.col_tuple if column is not None else None
    if entry.kind == "grand_total":
        if across is None:
            return result.grand_tot_vals.get(0)
        return result.col_tot_vals.get((across, 0))
    rows = result.row_tot_vals, result.cell_vals
    if entry.kind == "subtotal":
        rows = result.sub_row_tot_vals, result.sub_cell_vals
    if across is None:
        return rows[0].get((entry.key_tuple, 0))
    return rows[1].get((entry.key_tuple, across, 0))


def _grid(report: _Report, result: PivotGridResult) -> list[list[Any]]:
    """The cells of the report, row by row, as Excel's tabular form places them."""
    layout, slices = report.layout, result.col_slices
    captions: list[Any] = [spec.name for spec in layout.rows]
    grid: list[list[Any]] = []
    if layout.columns:
        column = layout.columns[0]
        top = [report.data_caption, *[None] * (len(captions) - 1), column.name]
        grid.append(top + [None] * (len(slices) - 1))
        heads = [
            safe_tr("总计")
            if s.col_tuple is None
            else report.labels[(column.col_idx, s.col_tuple[0])]
            for s in slices
        ]
        grid.append(captions + heads)
    else:
        grid.append([*captions, report.data_caption])

    function = layout.values[0].agg_func
    for entry in result.row_entries:
        labels: list[Any] = [None] * len(captions)
        if entry.kind == "grand_total":
            labels[0] = safe_tr("总计")
        elif entry.kind == "subtotal":
            item = report.labels[(layout.rows[entry.level].col_idx, entry.key_tuple[-1])]
            labels[entry.level] = safe_tr("{0} 汇总").format(to_str(item))
        else:
            for i, key in enumerate(entry.labels):
                if key:
                    labels[i] = report.labels[(layout.rows[i].col_idx, key)]
        cells: list[Any] = []
        for s in slices:
            bucket = _bucket(result, entry, s if layout.columns else None)
            total = aggregate_values(bucket, function) if bucket else None
            if isinstance(total, float) and total.is_integer():
                total = int(total)
            cells.append(total)
        grid.append(labels + cells)
    return grid


def _describe(report: _Report, result: PivotGridResult, rect: tuple[int, int, int, int]) -> bytes:
    """The definition with the place and the rows the report has now, for its PivotView."""
    root, layout = report.root, report.layout
    space = str(root.tag).rpartition("}")[0]
    prefix = f"{space}}}" if space else ""
    location = _child(root, "location")
    assert location is not None
    location.set("ref", range_name(dict(zip(("r1", "c1", "r2", "c2"), rect, strict=True))))
    location.set("firstHeaderRow", "1")
    location.set("firstDataRow", "2" if layout.columns else "1")
    location.set("firstDataCol", str(len(layout.rows)))
    for name in ("rowItems", "colItems"):
        old = _child(root, name)
        if old is not None:
            root.remove(old)
    row_items = ET.SubElement(root, f"{prefix}rowItems")
    for entry in result.row_entries:
        item = ET.SubElement(row_items, f"{prefix}i")
        count = 1
        if entry.kind == "grand_total":
            item.set("t", "grand")
        elif entry.kind == "subtotal":
            item.set("t", "default")
            item.set("r", str(entry.level))
        else:
            first = next(i for i, label in enumerate(entry.labels) if label)
            item.set("r", str(first))
            count = len(entry.labels) - first
        for _ in range(count):
            ET.SubElement(item, f"{prefix}x")
    col_items = ET.SubElement(root, f"{prefix}colItems")
    for s in result.col_slices:
        item = ET.SubElement(col_items, f"{prefix}i")
        if s.is_grand_total:
            item.set("t", "grand")
    return ET.tostring(root)


def _is_empty(sheet: SheetDataModel, rect: tuple[int, int, int, int]) -> bool:
    r1, c1, r2, c2 = rect
    return not any(
        r1 <= r <= r2 and c1 <= c <= c2 and (cell.formula or cell.value not in (None, ""))
        for (r, c), cell in sheet.cells.items()
    )


def _fill(table: PivotTable, cache: PivotCache, workbook: WorkbookModel) -> None:
    sheet = workbook.get_sheet_by_name(table.sheet_name)
    _need(sheet is not None and table.location_ref is not None, "no place")
    assert sheet is not None and table.location_ref is not None
    source = _source(cache, workbook)
    _need(_is_empty(sheet, table.location_ref), "the cells are there")
    report = _read_report(table, *source)
    result = PivotCalculationEngine().calculate(workbook, report.layout)
    _need(bool(result.sorted_row_tuples), "no data")
    grid = _grid(report, result)
    r1, c1 = table.location_ref[:2]
    rect = (r1, c1, r1 + len(grid) - 1, c1 + len(grid[0]) - 1)
    _need(rect[2] < MAXR and rect[3] < MAXC and _is_empty(sheet, rect), "no room")
    view = parse_pivot_view(_describe(report, result, rect), workbook.theme_colors)
    assert view is not None

    texts = {(r1 + i, c1 + j): v for i, row in enumerate(grid) for j, v in enumerate(row)}
    filters = zip(view.page_cells, report.layout.filters, report.pages, strict=False)
    for (r, c), spec, shown in filters:
        if _is_empty(sheet, (r, c - 1, r, c)):
            texts |= {(r, c - 1): spec.name, (r, c): shown}
    was_dirty = sheet.dirty
    for (r, c), value in texts.items():
        if value is None:
            continue
        cell = sheet.cells.get((r, c)) or sheet.new_cell(r, c)
        cell.value = value
        sheet.set_cell(r, c, cell)
    sheet.dirty = was_dirty  # the file is as it was
    for i, old in enumerate(sheet.pivot_views):
        if (old.name, old.r1, old.c1) == (view.name, r1, c1):
            sheet.pivot_views[i] = view


def fill_empty_pivots(workbook: WorkbookModel) -> None:
    """Calculate every PivotTable of a workbook just read that has no cells yet."""
    pivots = workbook.extra.get("pivots")
    if not pivots:
        return
    for table in pivots.tables:
        cache = pivots.find_cache(table.cache_id)
        if cache is None:
            continue
        try:
            _fill(table, cache, workbook)
        except _Unsupported as reason:
            logger.debug("PivotTable %r is shown as stored: %s", table.name, reason)
        except Exception:  # the workbook opens without the report, as the file has it
            logger.exception("PivotTable %r could not be calculated", table.name)
