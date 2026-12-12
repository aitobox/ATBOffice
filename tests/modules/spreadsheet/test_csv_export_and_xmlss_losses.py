# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""CSV export origin and encoding, and XML Spreadsheet 2003 loss report (#594)."""

from __future__ import annotations

from pathlib import Path

from atboffice.core.compat import ledger_losses
from atboffice.modules.spreadsheet.io.csv_io import export_csv, read_csv, write_csv
from atboffice.modules.spreadsheet.models.sheet_model import SheetDataModel
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel


def test_csv_starts_at_a1_and_reopens_in_place(tmp_path: Path):
    sheet = SheetDataModel()
    sheet.set_cell_value(2, 2, "x")
    text = export_csv(sheet)
    assert text.splitlines()[0] == ",,"
    assert text.splitlines()[2] == ",,x"
    path = tmp_path / "c3.csv"
    write_csv(sheet, path, bom=False)
    back = SheetDataModel()
    read_csv(path, back)
    assert back.get_cell_value(2, 2) == "x"


def test_csv_bom_option(tmp_path: Path):
    sheet = SheetDataModel()
    sheet.set_cell_value(0, 0, "中文")
    with_bom, without = tmp_path / "a.csv", tmp_path / "b.csv"
    write_csv(sheet, with_bom, bom=True)
    write_csv(sheet, without, bom=False)
    assert with_bom.read_bytes().startswith(b"\xef\xbb\xbf")
    assert not without.read_bytes().startswith(b"\xef\xbb\xbf")
    assert b"\r\r\n" not in with_bom.read_bytes()
    back = SheetDataModel()
    read_csv(with_bom, back)
    assert back.get_cell_value(0, 0) == "中文"


def test_csv_bom_defaults_to_windows(tmp_path: Path, monkeypatch):
    import atboffice.modules.spreadsheet.io.csv_io as csv_io

    sheet = SheetDataModel()
    sheet.set_cell_value(0, 0, "a")
    monkeypatch.setattr(csv_io.sys, "platform", "win32")
    write_csv(sheet, tmp_path / "w.csv")
    assert (tmp_path / "w.csv").read_bytes().startswith(b"\xef\xbb\xbf")
    monkeypatch.setattr(csv_io.sys, "platform", "darwin")
    write_csv(sheet, tmp_path / "m.csv")
    assert not (tmp_path / "m.csv").read_bytes().startswith(b"\xef\xbb\xbf")


def test_csv_warns_only_active_sheet_saved():
    wb = WorkbookModel()
    wb.add_sheet("Second")
    losses = ledger_losses(wb, wb.sheets[0], Path("out.csv"))
    assert losses and losses[0].count == 1


def test_xml_2003_lists_lost_features():
    wb = WorkbookModel()
    sheet = wb.active_sheet
    sheet.set_cell_value(0, 0, 1)
    sheet.set_comment(0, 0, "note")
    sheet.freeze_rows = 1
    sheet.extra["print_setup"] = {"orientation": "landscape"}
    from atboffice.modules.spreadsheet.models import defined_names

    defined_names.set_name(wb, "Total", "Sheet1!$A$1")
    losses = ledger_losses(wb, sheet, Path("out.xml"))
    assert len(losses) == 4
    assert ledger_losses(WorkbookModel(), WorkbookModel().active_sheet, Path("x.xml")) == []
