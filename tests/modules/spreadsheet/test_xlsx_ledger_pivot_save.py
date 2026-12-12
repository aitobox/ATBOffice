# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""PivotTables created in Ledger are saved to .xlsx and reopen as pivots (#594)."""

from __future__ import annotations

import io
import zipfile

from lxml import etree

from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models.pivot_model import PivotConfig, build_pivot_table
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel


def _workbook() -> WorkbookModel:
    wb = WorkbookModel()
    sheet = wb.active_sheet
    for r, (k, v) in enumerate([("Region", "Sales"), ("East", 1), ("West", 2), ("East", 3)]):
        sheet.set_cell_value(r, 0, k)
        sheet.set_cell_value(r, 1, v)
    cfg = PivotConfig(
        source_sheet="Sheet1", source_range=(0, 0, 3, 1), row_field_col=0, data_field_col=1
    )
    build_pivot_table(wb, cfg)
    return wb


def test_new_pivot_parts_are_written_and_wired():
    data = write_xlsx(_workbook())
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = z.namelist()
        cache = next(n for n in names if n.startswith("xl/pivotCache/pivotCacheDefinition"))
        table = next(n for n in names if n.startswith("xl/pivotTables/pivotTable"))
        ct = z.read("[Content_Types].xml").decode()
        wb_xml = z.read("xl/workbook.xml").decode()
        wb_rels = z.read("xl/_rels/workbook.xml.rels").decode()
        sheet_rels = "".join(
            z.read(n).decode() for n in names if n.startswith("xl/worksheets/_rels/")
        )
        cache_root = etree.fromstring(z.read(cache))
        table_root = etree.fromstring(z.read(table))
    assert "pivotCacheDefinition+xml" in ct and "pivotTable+xml" in ct
    assert "<pivotCaches>" in wb_xml and "pivotCacheDefinition" in wb_rels
    assert "pivotTable" in sheet_rels
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    assert cache_root.get("refreshOnLoad") == "1"
    assert [f.get("name") for f in cache_root.findall(".//m:cacheField", ns)] == [
        "Region",
        "Sales",
    ]
    assert table_root.find("m:rowFields/m:field", ns).get("x") == "0"
    assert table_root.find("m:dataFields/m:dataField", ns).get("fld") == "1"


def test_saved_pivot_reopens_and_saves_once():
    wb = _workbook()
    first = write_xlsx(wb)
    second = write_xlsx(wb)  # saving twice must not duplicate the parts
    with zipfile.ZipFile(io.BytesIO(second)) as z:
        assert sum(n.startswith("xl/pivotTables/") for n in z.namelist()) == 1
    back = read_xlsx(first)
    pivots = back.extra.get("pivots")
    assert pivots is not None and len(pivots.tables) == 1 and len(pivots.caches) == 1
    again = write_xlsx(back)
    with zipfile.ZipFile(io.BytesIO(again)) as z:
        assert sum(n.startswith("xl/pivotTables/") for n in z.namelist()) == 1
