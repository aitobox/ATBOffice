# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""OOXML parts for PivotTables created in Ledger.

Imported PivotTables are carried through a save byte for byte (``pivot_model``).
Reports built in Ledger (``PivotReport`` on a sheet) have no parts yet, so before
each save they get a pivot cache definition and a pivot table definition. The
cache is written without records and with ``refreshOnLoad``, so Excel rebuilds
the table from the source range when it opens the file.
"""

from __future__ import annotations

import re
from typing import Any
from xml.sax.saxutils import quoteattr

from atboffice.modules.spreadsheet.calc.references import range_name
from atboffice.modules.spreadsheet.models.pivot_model import (
    PivotCache,
    PivotCacheSource,
    PivotContainer,
    PivotTable,
)

_NS = (
    'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
)
_SUBTOTALS = {"sum", "count", "average", "max", "min", "product", "countNums"}


def sync_ledger_pivots(workbook: Any) -> None:
    """Give every Ledger-built PivotReport a cache and table in ``extra["pivots"]``."""
    container = workbook.extra.get("pivots")
    if container is not None:
        container.caches = [c for c in container.caches if not c.generated]
        container.tables = [t for t in container.tables if not t.generated]
    reports = [(sh, rep) for sh in workbook.sheets for rep in getattr(sh, "pivot_reports", [])]
    if not reports:
        if container is not None and not container.caches and not container.tables:
            workbook.extra.pop("pivots", None)
        return
    if container is None:
        container = PivotContainer()
        workbook.extra["pivots"] = container
    for sheet, report in reports:
        source = workbook.get_sheet_by_name(report.layout.source_sheet)
        if source is None:
            continue
        cache_id = max((c.cache_id for c in container.caches), default=0) + 1
        n = _next_part_number(container)
        cache = PivotCache(
            cache_id=cache_id,
            part_name=f"xl/pivotCache/pivotCacheDefinition{n}.xml",
            sources=[
                PivotCacheSource(
                    kind="worksheet", sheet_name=source.name, ref=report.layout.source_range
                )
            ],
            rel_id=f"rIdPivotCache{cache_id}",
            generated=True,
        )
        cache.raw_bytes, axis_items = _cache_xml(source, report.layout)
        table = PivotTable(
            part_name=f"xl/pivotTables/pivotTable{n}.xml",
            name=report.name,
            sheet_name=sheet.name,
            cache_id=cache_id,
            location_ref=_location(report),
            rel_id=f"rIdPivot{cache_id}",
            generated=True,
        )
        table.raw_bytes = _table_xml(report, cache_id, table.location_ref, axis_items)
        container.caches.append(cache)
        container.tables.append(table)


def _next_part_number(container: PivotContainer) -> int:
    numbers = [
        int(m.group(1))
        for part in [c.part_name for c in container.caches]
        + [t.part_name for t in container.tables]
        if (m := re.search(r"(\d+)\.xml$", part))
    ]
    return max(numbers, default=0) + 1


def _location(report: Any) -> tuple[int, int, int, int]:
    r1, c1, r2, c2 = report.bbox
    if report.layout.filters:
        r1 = min(r2, r1 + 2)  # page fields sit above the table
    return (r1, c1, r2, c2)


def _cache_xml(source: Any, layout: Any) -> tuple[bytes, dict[int, list[Any]]]:
    """Cache definition bytes, and the shared items of each axis field."""
    r1, c1, r2, c2 = layout.source_range
    axis = {f.col_idx for f in (*layout.rows, *layout.columns, *layout.filters)}
    fields: list[str] = []
    items: dict[int, list[Any]] = {}
    for c in range(c1, c2 + 1):
        head = source.get_cell_value(r1, c)
        name = str(head) if head not in (None, "") else f"Column{c - c1 + 1}"
        values = [source.get_cell_value(r, c) for r in range(r1 + 1, r2 + 1)]
        if c in axis:
            uniq: list[Any] = []
            for v in values:
                if v not in uniq:
                    uniq.append(v)
            items[c] = uniq
            shared = f'<sharedItems count="{len(uniq)}">{"".join(map(_item, uniq))}</sharedItems>'
        else:
            nums = [v for v in values if isinstance(v, (int, float)) and not isinstance(v, bool)]
            if nums and len(nums) == len([v for v in values if v not in (None, "")]):
                shared = (
                    '<sharedItems containsSemiMixedTypes="0" containsString="0" '
                    f'containsNumber="1" minValue="{min(nums)}" maxValue="{max(nums)}"/>'
                )
            else:
                shared = "<sharedItems/>"
        fields.append(f'<cacheField name={quoteattr(name)} numFmtId="0">{shared}</cacheField>')
    ref = range_name({"r1": r1, "c1": c1, "r2": r2, "c2": c2})
    xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        f'<pivotCacheDefinition {_NS} saveData="0" refreshOnLoad="1" createdVersion="3" '
        f'refreshedVersion="3" minRefreshableVersion="3" recordCount="{r2 - r1}">'
        f'<cacheSource type="worksheet"><worksheetSource ref="{ref}" '
        f"sheet={quoteattr(source.name)}/></cacheSource>"
        f'<cacheFields count="{len(fields)}">{"".join(fields)}</cacheFields>'
        "</pivotCacheDefinition>"
    )
    return xml.encode("utf-8"), items


def _item(v: Any) -> str:
    if v is None or v == "":
        return "<m/>"
    if isinstance(v, bool):
        return f'<b v="{int(v)}"/>'
    if isinstance(v, (int, float)):
        return f'<n v="{v}"/>'
    return f"<s v={quoteattr(str(v))}/>"


def _table_xml(
    report: Any,
    cache_id: int,
    location: tuple[int, int, int, int],
    axis_items: dict[int, list[Any]],
) -> bytes:
    layout = report.layout
    r1, c1, r2, c2 = layout.source_range
    rows = {f.col_idx for f in layout.rows}
    cols = {f.col_idx for f in layout.columns}
    pages = {f.col_idx for f in layout.filters}
    data = {v.col_idx for v in layout.values}
    pfields = []
    for c in range(c1, c2 + 1):
        attrs = ' showAll="0"'
        if c in rows:
            attrs = ' axis="axisRow"' + attrs
        elif c in cols:
            attrs = ' axis="axisCol"' + attrs
        elif c in pages:
            attrs = ' axis="axisPage"' + attrs
        if c in data:
            attrs = ' dataField="1"' + attrs
        if c in axis_items:
            n = len(axis_items[c])
            its = "".join(f'<item x="{i}"/>' for i in range(n)) + '<item t="default"/>'
            pfields.append(f'<pivotField{attrs}><items count="{n + 1}">{its}</items></pivotField>')
        else:
            pfields.append(f"<pivotField{attrs}/>")

    def field_list(tag: str, specs: list[Any]) -> str:
        xs = [f'<field x="{f.col_idx - c1}"/>' for f in specs]
        return f'<{tag} count="{len(xs)}">{"".join(xs)}</{tag}>' if xs else ""

    col_fields = field_list("colFields", layout.columns)
    if len(layout.values) > 1:
        xs = [f'<field x="{f.col_idx - c1}"/>' for f in layout.columns] + ['<field x="-2"/>']
        col_fields = f'<colFields count="{len(xs)}">{"".join(xs)}</colFields>'
    page_xml = ""
    if layout.filters:
        pf = "".join(f'<pageField fld="{f.col_idx - c1}" hier="-1"/>' for f in layout.filters)
        page_xml = f'<pageFields count="{len(layout.filters)}">{pf}</pageFields>'
    dfs = "".join(
        f'<dataField name={quoteattr(v.display_label)} fld="{v.col_idx - c1}" '
        f'subtotal="{v.agg_func if v.agg_func in _SUBTOTALS else "sum"}" '
        'baseField="0" baseItem="0"/>'
        for v in layout.values
    )
    lr1, lc1, lr2, lc2 = location
    ref = range_name({"r1": lr1, "c1": lc1, "r2": lr2, "c2": lc2})
    first_data_row = 2 if layout.columns or len(layout.values) > 1 else 1
    page_counts = ""
    if layout.filters:
        page_counts = f' rowPageCount="{len(layout.filters)}" colPageCount="1"'
    xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        f'<pivotTableDefinition {_NS} name={quoteattr(report.name)} cacheId="{cache_id}" '
        'dataCaption="Values" updatedVersion="3" minRefreshableVersion="3" '
        'createdVersion="3" useAutoFormatting="1" itemPrintTitles="1" indent="0" '
        'outline="1" outlineData="1">'
        f'<location ref="{ref}" firstHeaderRow="1" firstDataRow="{first_data_row}" '
        f'firstDataCol="1"{page_counts}/>'
        f'<pivotFields count="{c2 - c1 + 1}">{"".join(pfields)}</pivotFields>'
        f"{field_list('rowFields', layout.rows)}{col_fields}{page_xml}"
        f'<dataFields count="{len(layout.values)}">{dfs}</dataFields>'
        '<pivotTableStyleInfo name="PivotStyleLight16" showRowHeaders="1" '
        'showColHeaders="1" showRowStripes="0" showColStripes="0" showLastColumn="1"/>'
        "</pivotTableDefinition>"
    )
    return xml.encode("utf-8")
