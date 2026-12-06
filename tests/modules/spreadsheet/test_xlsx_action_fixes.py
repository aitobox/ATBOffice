# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Regression tests for XLSX round-trip and protection fixes from Ledger action suite."""

from __future__ import annotations

from PySide6.QtCore import Qt

from atboffice.modules.spreadsheet.dialogs.protect_dialog import (
    ProtectSheetDialog,
    ProtectWorkbookDialog,
)
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models.filter_model import AutoFilter, ColumnFilter
from atboffice.modules.spreadsheet.models.sheet_model import SheetDataModel
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel


def _write_read(wb: WorkbookModel) -> WorkbookModel:
    payload = write_xlsx(wb)
    return read_xlsx(payload)


def test_freeze_panes_round_trip_new_and_source_edited() -> None:
    wb = WorkbookModel()
    s1 = wb.active_sheet
    s1.set_cell_value(0, 0, "Header")
    s1.freeze_rows = 1
    s1.freeze_cols = 2

    s2 = wb.add_sheet("RowsOnly")
    s2.set_cell_value(0, 0, "Top")
    s2.freeze_rows = 3

    s3 = wb.add_sheet("ColsOnly")
    s3.set_cell_value(0, 0, "Left")
    s3.freeze_cols = 1

    wb2 = _write_read(wb)
    assert (wb2.sheets[0].freeze_rows, wb2.sheets[0].freeze_cols) == (1, 2)
    assert (wb2.sheets[1].freeze_rows, wb2.sheets[1].freeze_cols) == (3, 0)
    assert (wb2.sheets[2].freeze_rows, wb2.sheets[2].freeze_cols) == (0, 1)

    # Incremental save from loaded source package
    wb2.sheets[0].freeze_rows = 2
    wb2.sheets[0].freeze_cols = 3
    wb2.sheets[0].dirty = True
    wb3 = _write_read(wb2)
    assert (wb3.sheets[0].freeze_rows, wb3.sheets[0].freeze_cols) == (2, 3)


def test_hyperlinks_external_and_internal_round_trip() -> None:
    wb = WorkbookModel()
    s = wb.active_sheet
    s.set_cell_value(0, 0, "Docs")
    s.set_cell_value(1, 0, "Jump")
    s.links = [
        {
            "r": 0,
            "c": 0,
            "ref": "A1",
            "target": "https://example.org/docs",
            "location": "",
            "display": "Docs",
            "tooltip": "Open docs",
        },
        {
            "r": 1,
            "c": 0,
            "ref": "A2",
            "target": "",
            "location": "Sheet1!C5",
            "display": "Jump",
            "tooltip": "Go C5",
        },
    ]

    wb2 = _write_read(wb)
    links = wb2.sheets[0].links
    assert len(links) == 2
    assert links[0]["ref"] == "A1"
    assert links[0]["target"] == "https://example.org/docs"
    assert links[0]["display"] == "Docs"
    assert links[0]["tooltip"] == "Open docs"
    assert links[1]["ref"] == "A2"
    assert links[1]["location"] == "Sheet1!C5"


def test_autofilter_and_criteria_round_trip() -> None:
    wb = WorkbookModel()
    s = wb.active_sheet
    for r, val in enumerate(["Name", "Alpha", "Beta"]):
        s.set_cell_value(r, 0, val)
    s.auto_filter = AutoFilter(
        r1=0,
        c1=0,
        r2=2,
        c2=1,
        cols={0: ColumnFilter(values={"Alpha"})},
    )

    wb2 = _write_read(wb)
    af2 = wb2.sheets[0].auto_filter
    assert af2 is not None
    assert (af2.r1, af2.c1, af2.r2, af2.c2) == (0, 0, 2, 1)
    assert "filterColumn" in (wb2.sheets[0].extra.get("auto_filter_xml") or "")


def test_outline_levels_rows_and_cols_round_trip() -> None:
    wb = WorkbookModel()
    s = wb.active_sheet
    s.set_cell_value(1, 0, "GroupedRow")
    s.extra["outline_rows"] = {1: 1, 2: 2}
    s.extra["outline_cols"] = {2: 1, 3: 2}

    wb2 = _write_read(wb)
    assert wb2.sheets[0].extra.get("outline_rows") == {1: 1, 2: 2}
    assert wb2.sheets[0].extra.get("outline_cols") == {2: 1, 3: 2}


def test_sheet_and_workbook_protection_dialogs_round_trip(qapp) -> None:
    wb = WorkbookModel()
    s: SheetDataModel = wb.active_sheet
    s.set_cell_value(0, 0, "Locked")

    sdlg = ProtectSheetDialog(sheet_model=s)
    sdlg.check_protect_contents.setChecked(True)
    # Allow formatting cells while keeping sheet locked
    for idx in range(sdlg.list_permissions.count()):
        item = sdlg.list_permissions.item(idx)
        if item.data(Qt.ItemDataRole.UserRole) == "format_cells":
            item.setCheckState(Qt.CheckState.Checked)
    sdlg._on_ok()

    wdlg = ProtectWorkbookDialog(workbook_model=wb)
    wdlg.chk_structure.setChecked(True)
    wdlg._on_ok()

    wb2 = _write_read(wb)
    prot2 = wb2.sheets[0].protection
    assert prot2 is not None
    assert prot2.get("enabled") is True
    assert prot2.get("sheet") == "1"
    assert (prot2.get("attrs") or {}).get("formatCells") == "0"
    wb_prot = wb2.extra.get("protection") or {}
    assert wb_prot.get("lockStructure") == "1"
